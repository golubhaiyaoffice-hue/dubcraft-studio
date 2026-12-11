"""Small recoverable JSON write batch used only by speaker edits."""
from __future__ import annotations
import copy
import hashlib
import json
from pathlib import Path

from ..atomicio import atomic_write_json, read_json
from ..project import ProjectError


def _hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def _json_hash(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, indent=2).encode('utf-8')).hexdigest()


def _target(root, relative):
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()) or path.suffix != '.json' or Path(relative).is_absolute():
        raise ProjectError('SPEAKER_RECOVERY_INVALID', 'Invalid speaker transaction path')
    allowed = ('work/script/', 'work/speakers/', 'work/segments/', 'takes/')
    relative_path = path.relative_to(root.resolve()).as_posix()
    if not relative_path.startswith(allowed) and relative_path != 'work/ai_explain/narration_import.json':
        raise ProjectError('SPEAKER_RECOVERY_INVALID', 'Speaker transaction targets an unrelated artifact')
    return path


def recover(root):
    journal = root / 'work/speakers/pending-edit.json'
    data = read_json(journal, default={}) or {}
    if data.get('status') != 'pending':
        return False
    writes = data.get('writes', {})
    # Check the whole batch before touching any file. Never overwrite a newer edit.
    for relative, entry in writes.items():
        current = _hash(_target(root, relative))
        if current not in (entry['before'], _json_hash(entry['after'])):
            raise ProjectError('SPEAKER_RECOVERY_CONFLICT', f'Newer changes found in {relative}. Speaker recovery needs review.', 'Preserve pending-edit.json and review the conflicting file; do not force overwrite.')
    for relative, entry in writes.items():
        atomic_write_json(_target(root, relative), entry['after'])
    atomic_write_json(journal, {'status': 'complete', 'operation_id': data.get('operation_id'), 'revision': data.get('revision')})
    return True


class WriteBatch:
    def __init__(self, root):
        self.root = root
        self.writes = {}

    def write(self, path, value):
        relative = path.relative_to(self.root).as_posix()
        _target(self.root, relative)
        before = self.writes.get(relative, {}).get('before', _hash(path))
        self.writes[relative] = {'before': before, 'after': copy.deepcopy(value)}

    def commit(self, operation_id, revision):
        for relative, entry in self.writes.items():
            if _hash(_target(self.root, relative)) != entry['before']:
                raise ProjectError('REVISION_CONFLICT', f'{relative} changed before the speaker edit could be saved')
        journal = self.root / 'work/speakers/pending-edit.json'
        atomic_write_json(journal, {'status': 'pending', 'operation_id': operation_id, 'revision': revision, 'writes': self.writes})
        recover(self.root)
