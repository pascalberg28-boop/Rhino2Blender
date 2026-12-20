"""Create host-local paths without changing either application."""
import argparse
import json
import os
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1]
programs = Path(os.environ['ProgramFiles'])
parser = argparse.ArgumentParser()
parser.add_argument('--blender', type=Path, default=programs/'Blender Foundation/Blender 5.2/blender.exe')
parser.add_argument('--rhino', type=Path, default=programs/'Rhino 8/System/Rhino.exe')
parser.add_argument('--pythonw', type=Path, default=Path(sys.executable).with_name('pythonw.exe'))
args = parser.parse_args()
for path in vars(args).values():
    if not path.is_file():
        parser.error('Executable not found: ' + str(path))
for folder in ('local/transfers', 'local/downloads', 'assets/materials'):
    (root/folder).mkdir(parents=True, exist_ok=True)
config = root/'local/paths.json'
with config.open('x', encoding='ascii') as out:
    settings = {key: str(path.resolve()) for key, path in vars(args).items()}
    settings['transfers'] = 'local/transfers'
    json.dump(settings, out, indent=2)
print(config)