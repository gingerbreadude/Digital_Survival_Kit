"""Atomically preserve only the last successfully started receiver settings."""
import json
import os
from pathlib import Path
import tempfile
from receiver_config import settings

class LastReceiverStore:
    def __init__(self,path):self.path=Path(path)
    def read(self):
        if not self.path.exists():return None
        try:return settings(json.loads(self.path.read_text(encoding='utf-8')))
        except (ValueError,TypeError):raise ValueError('Last receiver settings could not be read. The file has been preserved.')
    def save(self,config):
        config=settings(config)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        descriptor,name=tempfile.mkstemp(prefix='last-receiver-',suffix='.tmp',dir=self.path.parent)
        try:
            with os.fdopen(descriptor,'w',encoding='utf-8') as handle:
                json.dump(config,handle,indent=2);handle.flush();os.fsync(handle.fileno())
            os.replace(name,self.path)
        finally:
            if os.path.exists(name):os.unlink(name)
