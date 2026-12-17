"""Small separable filters and peak candidates, implemented with NumPy."""

from __future__ import annotations

import numpy as np


def gaussian_axis(a, sigma, axis=-1, border="symmetric"):
    radius = int(4.0 * sigma + 0.5)
    if radius == 0:
        return a.copy()
    # Long kernels on a reference band are cheaper in the frequency domain.
    x = np.arange(-radius, radius + 1, dtype=float) / sigma
    kernel = np.exp(-0.5 * x**2)
    kernel = (kernel / kernel.sum()).astype(a.dtype)
    v = np.moveaxis(a, axis, -1)
    padded = np.pad(v, [(0, 0)] * (v.ndim - 1) + [(radius, radius)], mode=border)
    if radius > 50 and v.shape[-1] > 256:
        length = 1 << (padded.shape[-1] + len(kernel) - 2).bit_length()
        result = np.fft.irfft(np.fft.rfft(padded, n=length) * np.fft.rfft(kernel, n=length), n=length)[
            ..., 2 * radius : 2 * radius + v.shape[-1]
        ]
        result = result.astype(a.dtype)
    else:
        view = np.lib.stride_tricks.sliding_window_view(padded, len(kernel), axis=-1)
        result = np.einsum("...i,i->...", view, kernel)
    return np.moveaxis(result, -1, axis)


def box_axis(a, radius, axis=-1, border="constant"):
    """Odd-width box average with a float64 running sum."""
    v = np.moveaxis(a, axis, -1)
    padded = np.pad(v, [(0, 0)] * (v.ndim - 1) + [(radius, radius)], mode=border)
    total = np.zeros((*v.shape[:-1], padded.shape[-1] + 1), dtype=np.float64)
    np.cumsum(padded, axis=-1, dtype=np.float64, out=total[..., 1:])
    width = 2 * radius + 1
    result = (total[..., width:] - total[..., :-width]) / width
    return np.moveaxis(result.astype(a.dtype, copy=False), -1, axis)


def local_peaks(series, minimum=-np.inf, drop=0.0):
    """Interior maxima with the requested drop to either side."""
    a = series[1:-1]
    peaks = np.flatnonzero((a >= minimum) & (a > series[:-2]) & (a >= series[2:])) + 1
    if not drop:
        return peaks
    visible = []
    for i in peaks:
        left, right = series[:i][::-1], series[i + 1 :]

        def clears(side):
            decisive = np.flatnonzero((side <= series[i] - drop) | (side > series[i]))
            return decisive.size and side[decisive[0]] <= series[i] - drop

        if clears(left) and clears(right):
            visible.append(i)
    return np.array(visible, dtype=int)
