import numpy as np

from app.audio.stream import RingBuffer


def test_append_tail_basic_order():
    rb = RingBuffer(8)
    rb.append(np.arange(4, dtype=np.float32))
    rb.append(np.array([4, 5, 6, 7], dtype=np.float32))
    assert np.array_equal(rb.tail(), np.arange(8, dtype=np.float32))


def test_wraparound_keeps_latest():
    rb = RingBuffer(4)
    for i in range(6):
        rb.append(np.array([i], dtype=np.float32))
    assert np.array_equal(rb.tail(), np.array([2, 3, 4, 5], dtype=np.float32))
    assert rb.filled == 4


def test_tail_subset():
    rb = RingBuffer(10)
    rb.append(np.arange(10, dtype=np.float32))
    assert np.array_equal(rb.tail(3), np.array([7, 8, 9], dtype=np.float32))


def test_oversize_append_trims():
    rb = RingBuffer(4)
    rb.append(np.arange(10, dtype=np.float32))
    assert np.array_equal(rb.tail(), np.array([6, 7, 8, 9], dtype=np.float32))
