from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

import config
from utils import attachments
from tests.helpers import make_http_response


def make_attachment(filename="file.png", fail=False):
    attachment = MagicMock()
    attachment.filename = filename
    attachment.url = f"https://cdn.example/{filename}"
    attachment.content_type = "image/png"

    async def save(path):
        if fail:
            raise discord.HTTPException(make_http_response(404, "Not Found"), "expired")
        path.write_bytes(b"data")

    attachment.save = AsyncMock(side_effect=save)
    return attachment


def make_message(*items):
    message = MagicMock()
    message.id = 2
    message.channel.id = 1
    message.attachments = list(items)
    return message


@pytest.fixture
def attachments_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ATTACHMENTS_DIR", tmp_path)
    monkeypatch.setattr(config, "DOWNLOAD_ATTACHMENTS", True)
    return tmp_path


class TestSafeFilename:
    @pytest.mark.parametrize(
        "raw, expected",
        [
            ("photo.png", "photo.png"),
            ("../../etc/passwd", "passwd"),
            ("..\\..\\windows\\system.ini", "system.ini"),
            ("evil\x00.png", "evil.png"),
            ("  spaced.txt  ", "spaced.txt"),
        ],
    )
    def test_strips_paths_and_bad_chars(self, raw, expected):
        assert attachments._safe_filename(raw) == expected

    @pytest.mark.parametrize("raw", ["", "..", ".", "dir/", "   "])
    def test_falls_back_for_empty_names(self, raw):
        assert attachments._safe_filename(raw) == "attachment"


class TestSaveAttachments:
    async def test_no_attachments(self, attachments_dir):
        assert await attachments.save_attachments(make_message()) == []

    async def test_downloads_into_per_message_dir(self, attachments_dir):
        records = await attachments.save_attachments(make_message(make_attachment("../a.png")))

        expected_path = attachments_dir / "1" / "2" / "0_a.png"
        assert records == [{
            "filename": "../a.png",
            "url": "https://cdn.example/../a.png",
            "content_type": "image/png",
            "path": str(expected_path),
        }]
        assert expected_path.read_bytes() == b"data"

    async def test_duplicate_filenames_use_distinct_storage_paths(self, attachments_dir):
        records = await attachments.save_attachments(
            make_message(make_attachment("same.png"), make_attachment("same.png"))
        )

        assert records[0]["path"] != records[1]["path"]
        assert all(Path(record["path"]).read_bytes() == b"data" for record in records)

    async def test_failed_download_keeps_url(self, attachments_dir):
        records = await attachments.save_attachments(make_message(make_attachment(fail=True)))
        assert records[0]["path"] is None
        assert records[0]["url"].startswith("https://")

    async def test_download_disabled(self, attachments_dir, monkeypatch):
        monkeypatch.setattr(config, "DOWNLOAD_ATTACHMENTS", False)
        attachment = make_attachment()

        records = await attachments.save_attachments(make_message(attachment))

        assert records[0]["path"] is None
        attachment.save.assert_not_awaited()
        assert list(attachments_dir.iterdir()) == []


class TestDeleteAttachmentFiles:
    async def test_removes_files_and_empty_dir(self, tmp_path):
        message_dir = tmp_path / "1" / "2"
        message_dir.mkdir(parents=True)
        first, second = message_dir / "a.png", message_dir / "b.png"
        first.write_bytes(b"1")
        second.write_bytes(b"2")

        await attachments.delete_attachment_files([{"path": str(first)}, {"path": str(second)}])

        assert not message_dir.exists()

    async def test_keeps_dir_while_other_files_remain(self, tmp_path):
        kept, removed = tmp_path / "keep.png", tmp_path / "remove.png"
        kept.write_bytes(b"1")
        removed.write_bytes(b"2")

        await attachments.delete_attachment_files([{"path": str(removed)}])

        assert kept.exists()
        assert not removed.exists()

    async def test_ignores_missing_paths_and_files(self, tmp_path):
        await attachments.delete_attachment_files([{"path": None}, {}, {"path": str(tmp_path / "nope.png")}])
