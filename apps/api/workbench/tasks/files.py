"""Task-local, read-only views of uploaded files."""
import hashlib
import os
from pathlib import Path

from workbench.issues.read_tools import AnalysisReadTools
from workbench.questions.agent import AgentError


class TaskReadTools(AnalysisReadTools):
    def __init__(self, *, files: dict, storage_root: Path, **kwargs):
        super().__init__(**kwargs)
        self.files = {item['name']: (storage_root / item['object_key'], item['sha256']) for item in files.values()}

    def verify_files(self):
        for path, expected in self.files.values():
            digest = hashlib.sha256()
            try:
                with self._open(path.parent, [path.name], False) as fd:
                    size = 0
                    while chunk := os.read(fd, 1024 * 1024):
                        size += len(chunk)
                        if size > 10 * 1024 * 1024:
                            raise AgentError('input_file_changed')
                        digest.update(chunk)
            except ValueError as exc:
                raise AgentError('input_file_changed') from exc
            if digest.hexdigest() != expected:
                raise AgentError('input_file_changed')

    def _file_tools(self, path):
        if not isinstance(path, str):
            raise ValueError('resource unavailable')
        name = path.split('!/', 1)[0]
        if name not in self.files:
            raise ValueError('resource unavailable')
        return AnalysisReadTools(log_path=self.files[name][0], log_filename=name,
                                 page_size=self.page_size, read_size=self.read_size)

    def list_resources(self, kind, path='', offset=0):
        if kind != 'input':
            return super().list_resources(kind, path, offset)
        self._offset(offset)
        if path:
            return self._file_tools(path).list_resources('log', path, offset)
        names = sorted(self.files)
        end = offset + self.page_size
        return {'entries':[{'name':name, 'type':'file'} for name in names[offset:end]],
                'next_offset':end if end < len(names) else None}

    def read_resource(self, kind, path, offset=0):
        if kind != 'input':
            return super().read_resource(kind, path, offset)
        return self._file_tools(path).read_resource('log', path, offset)
