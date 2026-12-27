"""Spatial measurements on a common, bounded grayscale working image."""
import cv2
import numpy as np


def _seam(delta):
    scores = delta.mean(axis=1)
    i = int(scores.argmax())
    return dict(index=i + 1, mean_jump=round(float(scores[i]), 3),
                median_jump=round(float(np.median(scores)), 3))


def _row_shift(gray):
    # Compare adjacent rows over the same interior pixels for every offset.
    radius = min(8, gray.shape[1] // 4)
    if not radius:
        return None
    ref = gray[:-1, radius:-radius]
    width = ref.shape[1]
    costs = np.stack([np.abs(ref - gray[1:, start:start+width]).mean(axis=1)
                      for start in range(2*radius + 1)])
    best = costs.argmin(axis=0)
    gain = costs[radius] - costs.min(axis=0)
    usable = (ref.std(axis=1) >= 5) & (gain >= 2) & (gain >= .2*costs[radius])
    shifts = np.where(usable, best - radius, 0)
    top = sorted(np.flatnonzero(usable), key=lambda i: -gain[i])[:8]
    return dict(search_radius=radius, shifted_fraction=round(float(usable.mean()), 4),
                strongest=[dict(row=int(i+1), dx=int(shifts[i]), gain=round(float(gain[i]), 2))
                           for i in top])


def spatial_metrics(gray):
    if min(gray.size) < 3:
        return {}
    pixels = np.asarray(gray, dtype=np.float32)
    dx = np.abs(np.diff(pixels, axis=1))
    dy = np.abs(np.diff(pixels, axis=0))
    gx, gy = float(dx.mean()), float(dy.mean())
    high = pixels - cv2.GaussianBlur(pixels, (0, 0), 1.2)
    return dict(analysis_size=list(gray.size),
                laplacian_variance=round(float(cv2.Laplacian(pixels, cv2.CV_32F).var()), 3),
                high_pass_energy=round(float(np.mean(high**2)), 3),
                gradient_x=round(gx, 4), gradient_y=round(gy, 4),
                gradient_ratio_xy=round(gx/gy, 4) if gy else None,
                strongest_row_boundary=_seam(dy), strongest_column_boundary=_seam(dx.T),
                row_shift=_row_shift(pixels))
