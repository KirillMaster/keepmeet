import numpy as np

from keepmeet.recorder import downmix_stereo


def test_downmix_8ch_keeps_front_and_folds_center():
    frames = np.zeros((4, 8), dtype=np.int16)
    frames[:, 0] = 1000
    frames[:, 1] = -1000
    frames[:, 2] = 100
    out = np.frombuffer(downmix_stereo(frames.tobytes(), 8), dtype=np.int16).reshape(-1, 2)
    assert out.shape == (4, 2)
    assert out[0, 0] == 1070 and out[0, 1] == -929


def test_downmix_clips():
    frames = np.full((2, 8), 30000, dtype=np.int16)
    out = np.frombuffer(downmix_stereo(frames.tobytes(), 8), dtype=np.int16)
    assert out.max() == 32767
