import pytest

from utils.message_embeds import build_message_embed, build_message_files, is_image


def make_record(**overrides):
    record = {
        "message_id": 1,
        "author_id": 42,
        "channel_id": 7,
        "content": "hello",
        "attachments": [],
        "created_at": 1_700_000_000,
        "edited_at": None,
        "deleted_at": None,
    }
    record.update(overrides)
    return record


def field_names(embed):
    return [field.name for field in embed.fields]


@pytest.mark.parametrize("name, expected", [("a.PNG", True), ("b.jpeg", True), ("c.webp", True), ("d.txt", False), ("noext", False)])
def test_is_image(name, expected):
    assert is_image(name) is expected


class TestBuildMessageFiles:
    def test_includes_only_existing_local_files(self, tmp_path):
        existing = tmp_path / "pic.png"
        existing.write_bytes(b"data")
        record = make_record(attachments=[
            {"filename": "pic.png", "path": str(existing)},
            {"filename": "gone.png", "path": str(tmp_path / "gone.png")},
            {"filename": "remote.png", "path": None},
        ])

        files = build_message_files(record)

        assert [f.filename for f in files] == ["pic.png"]
        for f in files:
            f.close()

    def test_no_attachments(self):
        assert build_message_files(make_record()) == []


class TestBuildMessageEmbed:
    def test_basic_fields(self):
        embed = build_message_embed(make_record(), "Title")

        assert embed.title == "Title"
        assert embed.description == "hello"
        assert field_names(embed) == ["Author", "Channel", "Originally Sent"]
        assert "42" in embed.fields[0].value

    def test_empty_content_placeholder(self):
        assert build_message_embed(make_record(content=""), "T").description == "*No text content*"

    def test_long_content_is_limited_to_discord_embed_description_size(self):
        embed = build_message_embed(make_record(content="x" * 5000), "T")

        assert len(embed.description) == 4096
        assert embed.description.endswith("...")

    def test_edited_and_deleted_fields(self):
        embed = build_message_embed(make_record(edited_at=1, deleted_at=2), "T")
        assert "Last Edited" in field_names(embed)
        assert "Deleted" in field_names(embed)

    def test_first_available_image_is_previewed(self):
        record = make_record(attachments=[
            {"filename": "doc.txt", "path": "/x/doc.txt"},
            {"filename": "a.png", "path": "/x/a.png"},
            {"filename": "b.png", "path": "/x/b.png"},
        ])
        assert build_message_embed(record, "T").image.url == "attachment://a.png"

    def test_missing_attachments_are_listed(self):
        record = make_record(attachments=[
            {"filename": "lost1.png", "path": None},
            {"filename": "lost2.txt", "path": None},
        ])
        embed = build_message_embed(record, "T")

        assert embed.image.url is None
        unavailable = next(f for f in embed.fields if f.name == "Unavailable Attachments")
        assert unavailable.value == "lost1.png\nlost2.txt"
