"""Live RF FFT from the receiver's nonblocking, post-rotation IQ tap."""
from collections import deque
import os
from pathlib import Path
import socket
import stat
import struct
import threading
import time
import numpy as np


def fft_row(payload):
    if len(payload)!=8200:
        raise ValueError('Invalid IQ packet size')
    rate,center=struct.unpack('<II',payload[:8])
    if not 200000<=rate<=3200000 or not 500000<=center<=1800000000:
        raise ValueError('Invalid IQ metadata')
    samples=np.frombuffer(payload[8:],dtype=np.uint8).astype(np.float32)-127.5
    iq=samples[0::2]+1j*samples[1::2]
    iq-=iq.mean()
    window=np.hanning(len(iq))
    fft=np.fft.fftshift(np.fft.fft(iq*window))
    power=np.abs(fft)**2/(127.5*window.sum())**2
    power=power.reshape(2048,2).mean(axis=1)
    db=10*np.log10(np.maximum(power,1e-12))
    return rate,center,np.round(db,1).tolist()


class WaterfallTap:
    def __init__(self,path):
        self.path=Path(path)
        self.lock=threading.RLock()
        self.rows=deque(maxlen=240)
        self.sequence=0
        self.socket=None
        self.thread=None
        self.running=False
        self.owns_path=False

    def start(self):
        self.stop()
        self.path.parent.mkdir(parents=True,exist_ok=True)
        if self.path.exists():
            if not stat.S_ISSOCK(self.path.stat().st_mode):
                raise ValueError('Waterfall runtime path is occupied by another file')
            self.path.unlink()
        self.socket=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
        self.socket.bind(str(self.path));os.chmod(self.path,0o600)
        self.owns_path=True
        self.socket.settimeout(.5)
        with self.lock:
            self.rows.clear()
        self.running=True
        self.thread=threading.Thread(target=self.run,daemon=True);self.thread.start()

    def stop(self):
        self.running=False
        if self.socket:
            self.socket.close()
        if self.thread:
            self.thread.join(timeout=2)
        self.socket=None;self.thread=None
        if self.owns_path and self.path.exists() and stat.S_ISSOCK(self.path.stat().st_mode):
            self.path.unlink()
        self.owns_path=False

    def run(self):
        sock=self.socket
        while self.running:
            try:
                payload=sock.recv(9000)
                rate,center,power=fft_row(payload)
            except socket.timeout:
                continue
            except OSError:
                break
            except (ValueError,struct.error):
                continue
            with self.lock:
                self.sequence+=1
                self.rows.append(dict(sequence=self.sequence,rate=rate,center=center,power=power,time=time.time()))

    def snapshot(self,after):
        with self.lock:
            return dict(rows=[row for row in self.rows if row['sequence']>after][-20:],latest=self.sequence,active=self.running)
