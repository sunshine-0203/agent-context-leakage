"""Locate canonical run records and verify their compressed provenance."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

STUDY = Path(__file__).resolve().parents[1] / 'runs/current-study'


def study_for(path: Path) -> tuple[Path, dict] | None:
    for parent in path.resolve().parents:
        manifest = parent / 'study.json'
        if manifest.is_file():
            data = json.loads(manifest.read_text())
            if data.get('format') != 'restaurant-study-v1':
                raise ValueError(f'Unexpected study manifest: {manifest}')
            return parent, data
    return None


def run_folder(name: str) -> Path:
    manifest = json.loads((STUDY / 'study.json').read_text())
    return STUDY / manifest['runs'][name]


def related_run(folder: Path, name: str) -> Path:
    study = study_for(folder)
    if study:
        root, manifest = study
        return root / manifest['runs'][name]
    return folder.parent / name  # New, unbundled stages use sibling run folders.


def run_name(folder: Path) -> str:
    study = study_for(folder)
    if not study:
        return folder.name
    root, manifest = study
    relative = folder.resolve().relative_to(root).as_posix()
    for name, path in manifest['runs'].items():
        if path == relative:
            return name
    raise ValueError(f'Folder is not a recorded run: {folder}')


def read_bytes(path: Path) -> bytes:
    if path.is_file():
        return path.read_bytes()
    study = study_for(path)
    if not study:
        raise FileNotFoundError(path)
    root, manifest = study
    relative = path.resolve().relative_to(root).as_posix()
    if relative not in manifest['provenance']:
        raise FileNotFoundError(f'No raw or archived evidence for {path}')
    entry = manifest['provenance'][relative]
    with ZipFile(root / manifest['archive']['path']) as archive:
        raw = archive.read(entry['member'])
    if hashlib.sha256(raw).hexdigest() != entry['sha256']:
        raise ValueError(f'Archived evidence hash mismatch: {relative}')
    return raw


def read_json(path: Path) -> dict:
    return json.loads(read_bytes(path))


def history_data(primary: Path, case: str) -> dict:
    info = read_json(primary / 'results.json')['sources'][case]
    source = related_run(primary, info['run']) / 'results.json'
    raw = read_bytes(source)
    if hashlib.sha256(raw).hexdigest() != info['results_sha256']:
        raise ValueError(f'History differs from the handoff input: {case}')
    return json.loads(raw)


def verify_study(root: Path = STUDY) -> dict:
    manifest = json.loads((root / 'study.json').read_text())
    assert manifest['format'] == 'restaurant-study-v1'
    for relative, expected in manifest['files'].items():
        assert hashlib.sha256((root / relative).read_bytes()).hexdigest() == expected, relative
    archive_path = root / manifest['archive']['path']
    assert hashlib.sha256(archive_path.read_bytes()).hexdigest() == manifest['archive']['sha256']
    with ZipFile(archive_path) as archive:
        assert len(archive.namelist()) == manifest['archive']['unique_files']
        assert set(archive.namelist()) == {v['member'] for v in manifest['provenance'].values()}
        for relative, entry in manifest['provenance'].items():
            assert hashlib.sha256(archive.read(entry['member'])).hexdigest() == entry['sha256'], relative
    for duplicate in manifest['removed_duplicates'].values():
        assert manifest['files'][duplicate['path']] == duplicate['sha256']
    return {'raw_files': len(manifest['files']),
            'archived_provenance_paths': len(manifest['provenance']),
            'unique_archived_files': manifest['archive']['unique_files']}
