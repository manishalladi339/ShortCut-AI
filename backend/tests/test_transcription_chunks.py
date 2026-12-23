from services.transcription import chunk_ranges


def test_chunks_cover_audio_exactly():
    ranges = chunk_ranges(37 * 16000, 16000, [{"start": 8.5, "end": 9.5}])
    assert ranges[0] == (0, 9 * 16000)
    assert ranges[-1][1] == 37 * 16000
    assert all(a[1] == b[0] for a, b in zip(ranges, ranges[1:]))
    assert all(0 < end - start <= 14 * 16000 for start, end in ranges)
    assert chunk_ranges(0, 16000) == []
