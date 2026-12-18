"""Minimal cv2 compatibility shim for Android.

Chaquopy's index has no CPython 3.13 wheel for opencv-python, and the agent
only uses four tiny functions. They are implemented here with numpy (shipped
by the agent core). Drop this file next to the agent so `import cv2` resolves
to the shim.
"""
import numpy as np

COLOR_BGR2GRAY = 6
COLOR_RGB2GRAY = 7
THRESH_BINARY = 0
THRESH_TRUNC = 2


def inRange(src, lower, upper):
    s = np.asarray(src)
    lo = np.asarray(lower)
    hi = np.asarray(upper)
    mask = (s >= lo) & (s <= hi)
    if mask.ndim == 3:
        mask = mask.all(axis=2)
    return np.where(mask, 255, 0).astype(np.uint8)


def countNonZero(src):
    return int(np.count_nonzero(src))


def cvtColor(src, code):
    s = np.asarray(src)
    if code in (COLOR_BGR2GRAY, COLOR_RGB2GRAY):
        if code == COLOR_BGR2GRAY:
            b, g, r = s[..., 0].astype(np.float32), s[..., 1].astype(np.float32), s[..., 2].astype(np.float32)
        else:
            r, g, b = s[..., 0].astype(np.float32), s[..., 1].astype(np.float32), s[..., 2].astype(np.float32)
        gray = 0.114 * b + 0.587 * g + 0.299 * r
        return np.clip(np.round(gray), 0, 255).astype(np.uint8)
    raise NotImplementedError(f"cv2 shim: unsupported cvtColor code {code}")


def threshold(src, thresh, maxval, type_):
    s = np.asarray(src)
    if type_ == THRESH_BINARY:
        dst = np.where(s > thresh, maxval, 0).astype(np.uint8)
    elif type_ == THRESH_TRUNC:
        dst = np.where(s > thresh, thresh, s).astype(np.uint8)
    else:
        raise NotImplementedError(f"cv2 shim: unsupported threshold type {type_}")
    return float(thresh), dst
