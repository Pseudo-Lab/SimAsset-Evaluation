// Optional local side view. Files stay in this tab, outside the shared artifact store.
const hash = (value) => typeof value === 'string' && /^[0-9a-f]{64}$/.test(value);
const standard = ['timeseries.csv', 'timeseries_pick.csv', 'clip_visual.mp4'];

export function matchesSide(manifest, detail, sideHash) {
  if (
    !manifest ||
    !detail ||
    manifest.schema_version !== 1 ||
    detail.execution_status !== 'completed' ||
    detail.test_type !== 'pick' ||
    manifest.test !== 'pick' ||
    !hash(sideHash) ||
    manifest.files?.['clip_side.mp4']?.sha256 !== sideHash ||
    !(Number.isFinite(manifest.fps) && manifest.fps > 0)
  )
    return false;
  const identity = {
    run_id: detail.source_run_id,
    asset_id: detail.asset,
    asset_sha256: detail.asset_version,
    seed: detail.seed,
    condition: detail.config?.condition,
    common_hash: detail.config?.common_hash,
    common_version: detail.raw_meta?.common_version,
    scene_xml_sha256: detail.raw_meta?.scene_xml_sha256,
    mujoco: detail.engine_version,
    status: detail.source_status,
  };
  if (
    !hash(identity.asset_sha256) ||
    !hash(identity.scene_xml_sha256) ||
    !Object.entries(identity).every(
      ([key, value]) => value != null && value !== '' && manifest[key] === value
    )
  )
    return false;
  return standard.every((name) => {
    const matches = detail.artifacts.filter((a) => a.filename === name);
    return (
      matches.length === 1 && hash(matches[0].sha256) && matches[0].sha256 === manifest.files?.[name]?.sha256
    );
  });
}

export async function checkFiles(files, detail) {
  const manifestFile = files.find((f) => f.name === 'manifest.json'),
    side = files.find((f) => f.name === 'clip_side.mp4');
  if (
    files.length !== 2 ||
    !manifestFile ||
    !side ||
    !side.size ||
    manifestFile.size > 65536 ||
    side.size > 128 * 1024 * 1024
  )
    throw Error();
  const manifest = JSON.parse(await manifestFile.text());
  const buffer = await side.arrayBuffer();
  if (String.fromCharCode(...new Uint8Array(buffer, 4, 4)) !== 'ftyp') throw Error();
  const bytes = new Uint8Array(await crypto.subtle.digest('SHA-256', buffer));
  const digest = Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
  if (!matchesSide(manifest, detail, digest)) throw Error();
  return { video: new Blob([buffer], { type: 'video/mp4' }), fps: manifest.fps };
}
