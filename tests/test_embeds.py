import pytest

import config
from utils.embeds import error_embed, info_embed, success_embed


@pytest.mark.parametrize(
    "builder, prefix, color_attr",
    [
        (success_embed, "✅ ", "SUCCESS_COLOR"),
        (error_embed, "❌ ", "ERROR_COLOR"),
        (info_embed, "", "EMBED_COLOR"),
    ],
)
def test_builders_apply_title_prefix_color_and_timestamp(builder, prefix, color_attr):
    embed = builder("Title", "Body")

    assert embed.title == f"{prefix}Title"
    assert embed.description == "Body"
    assert embed.color.value == getattr(config, color_attr)
    assert embed.timestamp is not None


def test_description_is_optional():
    assert success_embed("Only title").description is None
