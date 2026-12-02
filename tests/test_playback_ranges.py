import asyncio

import anyio
import pytest


@pytest.mark.parametrize("disconnect", [None, "send", "receive"], ids=["complete", "send-error", "client-disconnect"])
def test_range_stream_uses_one_handle_and_closes_it(tmp_path, monkeypatch, disconnect):
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    from app.api.playback import _RangeResponse

    clip = tmp_path / "clip.mp4"
    data = bytes(range(256)) * 12288
    clip.write_bytes(data)
    start, length = 137, 2 * 1024 * 1024 + 19
    opened = []
    open_file = anyio.open_file

    async def track_open(path, mode):
        file = await open_file(path, mode)
        opened.append(file.wrapped)
        return file

    monkeypatch.setattr(anyio, "open_file", track_open)

    async def request():
        response = _RangeResponse(clip, start, length, "video/mp4", {"Content-Length": str(length)})
        received = bytearray()
        first_chunk = anyio.Event()

        async def send(message):
            if message["type"] == "http.response.start":
                assert message["status"] == 206
                return
            received.extend(message["body"])
            first_chunk.set()
            if disconnect == "send":
                raise OSError("client disconnected")
            if disconnect == "receive":
                await anyio.sleep_forever()

        async def receive():
            if disconnect is None:
                await anyio.sleep_forever()
            await first_chunk.wait()
            return {"type": "http.disconnect"}

        scope = {"type": "http", "asgi": {"spec_version": "2.3"}}
        with anyio.fail_after(5):
            if disconnect == "send":
                with pytest.raises(OSError, match="client disconnected"):
                    await response.stream_response(send)
            else:
                await response(scope, receive, send)
        if disconnect is None:
            assert received == data[start : start + length]
        else:
            assert received == data[start : start + 1024 * 1024]

    asyncio.run(request())
    assert len(opened) == 1 and opened[0].closed
