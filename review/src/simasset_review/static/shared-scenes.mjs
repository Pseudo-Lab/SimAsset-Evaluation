// Addresses identify a frozen citation, or a file opened without a cited time.
export function sharedSceneAddress(run, artifact, reference) {
  return {runId:run.run_id, artifactId:artifact.artifact_id, cited:reference!==undefined,
    seconds:reference?.seconds??null};
}

// One entry per scene the server grouped: both clips of a run at the same second are one scene.
// The address opens the first cited file (the visual clip when it was cited).
export function sharedSceneEntries(result) {
  return (result.scenes??[]).flatMap(scene=>{
    const run=result.runs.find(item=>item.run_id===scene.run_id);
    const artifacts=scene.artifact_ids.map(id=>run?.artifacts.find(item=>item.artifact_id===id)).filter(Boolean);
    const artifact=artifacts[0];
    const reference=artifact?.references.find(item=>item.seconds===scene.seconds);
    if(!run||!reference)return [];
    return [{run,artifact,artifacts,reference,reviews:scene.reviews,reasons:scene.reasons,
      address:sharedSceneAddress(run,artifact,reference)}];
  });
}

const hash = value => (value ?? '').toLowerCase();
const videoCompanion = {'clip_visual.mp4':'clip_collision.mp4','clip_collision.mp4':'clip_visual.mp4'};
function sameArtifact(fixed, stored) {
  return fixed.artifact_id===stored.artifact_id && fixed.filename===stored.filename &&
    fixed.artifact_type===stored.artifact_type;
}

export function resolveSharedScene(previous, publication, address, detail, variantId) {
  if (!publication?.outcomes || publication.round_id!==previous.round_id ||
      publication.asset_hash!==previous.asset_hash || !detail ||
      detail.asset_version!==publication.asset_hash) return null;
  const fixed = publication.runs.find(run=>run.run_id===address.runId);
  const original = previous.runs.find(run=>run.run_id===address.runId);
  if (!fixed || !original || detail.run_id!==fixed.run_id ||
      fixed.source_variant_id!==original.source_variant_id ||
      detail.variant_id!==(fixed.source_variant_id??variantId) ||
      (fixed.source_variant_id && (fixed.source_namespace!==original.source_namespace ||
        detail.source_namespace!==fixed.source_namespace || detail.batch!==fixed.isaac_batch ||
        fixed.isaac_batch!==original.isaac_batch)) ||
      fixed.test_type!==original.test_type || fixed.condition!==original.condition || fixed.seed!==original.seed ||
      hash(fixed.common_hash)!==hash(original.common_hash) || detail.test_type!==fixed.test_type ||
      (detail.config?.condition??null)!==(fixed.condition??null) || detail.seed!==fixed.seed ||
      hash(detail.config?.common_hash)!==hash(fixed.common_hash)) return null;

  const matches = candidate=>detail.artifacts.some(stored=>sameArtifact(candidate,stored));
  const artifact = fixed.artifacts.find(item=>item.artifact_id===address.artifactId);
  const before = original.artifacts.find(item=>item.artifact_id===address.artifactId);
  if (!artifact || !before || !sameArtifact(before,artifact) || before.channel!==artifact.channel || !matches(artifact))
    return null;
  const reference = address.cited ? artifact.references.find(item=>item.seconds===address.seconds) : undefined;
  if (address.cited && !reference) return null;
  const peer = artifact.channel==='video' ? fixed.artifacts.find(item=>
    item.channel==='video' && item.filename===videoCompanion[artifact.filename] && matches(item) &&
    original.artifacts.some(stored=>sameArtifact(item,stored)&&stored.channel==='video')) : undefined;
  return {run:fixed,artifact,peer,seconds:reference?.seconds??null};
}

export function seekSharedScene(video, seconds) {
  if (!Number.isFinite(seconds) || seconds<0) return 'unrecorded';
  if (!Number.isFinite(video.duration) || video.duration<=0 || seconds>video.duration) return 'unavailable';
  video.currentTime=seconds;
  return 'positioned';
}

export class SharedSceneRequest {
  #active;

  begin() {
    this.cancel();
    this.#active = new AbortController();
    return this.#active.signal;
  }

  owns(signal) {
    return this.#active?.signal===signal && !signal.aborted;
  }

  cancel() {
    this.#active?.abort();
    this.#active=undefined;
  }
}
