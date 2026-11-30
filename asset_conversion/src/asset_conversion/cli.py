import argparse
import json
import sys
from pathlib import Path

DATASET = 'nvidia/simready-assets'
# Images are not needed for physics conversion and make up most of each package.
IMAGES = ['*.png', '*.jpg', '*.jpeg', '*.exr', '*.hdr', '*.tga', '*.dds', '*.ktx*']


def fetch(args):
    from huggingface_hub import snapshot_download
    snapshot_download(DATASET, repo_type='dataset', revision=args.revision, local_dir=args.dest,
                      allow_patterns=[f'{a}/**' for a in args.assets], ignore_patterns=IMAGES)
    print(json.dumps({'dataset': DATASET, 'revision': args.revision, 'dest': str(args.dest), 'assets': args.assets}))


def convert(args):
    from asset_conversion.convert import convert as run
    failed = False
    for asset_dir in args.asset_dirs:
        source = {'dataset': DATASET, 'revision': args.revision} if args.revision else None
        meta = run(asset_dir, args.out, threshold=args.threshold, seed=args.seed, source=source)
        # missing_inertial is reported, not delivered: the protocol forbids inventing mass.
        ok = all(v is True for v in meta['checks'].values()) and not meta['checks'].get('missing_inertial')
        failed |= not ok
        print(json.dumps({'asset': meta['asset'], 'pieces': meta['decomposition']['pieces'], 'ok': ok, 'checks': meta['checks']}, ensure_ascii=False))
    return 2 if failed else 0


def main(argv=None):
    from asset_conversion.convert import DEFAULT_THRESHOLD
    parser = argparse.ArgumentParser(prog='simasset-convert', description='SimReady USD -> MuJoCo 3.17 MJCF')
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('fetch', help='download SimReady assets without images')
    p.add_argument('assets', nargs='+')
    p.add_argument('--revision', required=True, help='dataset commit to pin')
    p.add_argument('--dest', type=Path, required=True)
    p.set_defaults(func=fetch)
    p = sub.add_parser('simready', help='convert downloaded SimReady asset folders')
    p.add_argument('asset_dirs', nargs='+', type=Path)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--threshold', type=float, default=DEFAULT_THRESHOLD, help='CoACD concavity threshold')
    p.add_argument('--seed', type=int, default=0)
    p.add_argument('--revision', help='dataset revision, recorded in meta.json')
    p.set_defaults(func=convert)
    args = parser.parse_args(argv)
    return args.func(args) or 0


if __name__ == '__main__':
    sys.exit(main())
