from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from app.core.translator import translator
from app.markup.nodes import (
    ActionRowGroup,
    GalleryNode,
    ImageNode,
    SectionNode,
    SeparatorNode,
    ThumbnailNode,
)

if TYPE_CHECKING:
    from app.markup.nodes import ButtonNode, ParsedTemplate

_VALID_COLORS = {"blurple", "green", "red", "grey"}
_VALID_MODES = {"toggle", "add", "remove"}
_VALID_SIZES = {"small", "large"}
_MIN_SNOWFLAKE = 10**17
_MAX_SNOWFLAKE = 10**19
_TEMPLATE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


@dataclass
class _SeenButtons:
    role_ids: set[int] = field(default_factory=set)
    role_names: set[str] = field(default_factory=set)
    template_refs: set[str] = field(default_factory=set)


@dataclass
class _Errors:
    lang: str
    messages: list[str] = field(default_factory=list)

    def add(self, key: str, **kwargs: Any) -> None:
        self.messages.append(translator.translate(key, lang=self.lang, **kwargs))


def _validate_webhook(template: ParsedTemplate, errors: _Errors) -> None:
    if template.webhook.name is not None:
        name = template.webhook.name
        if not (1 <= len(name) <= 80):
            errors.add("val_webhook_name_length", length=len(name))

    if template.webhook.avatar_url is not None:
        url = template.webhook.avatar_url
        if not url.startswith(("http://", "https://")):
            errors.add("val_webhook_avatar_url", url=url)


def _validate_template_button(location: str, btn: ButtonNode, errors: _Errors) -> None:
    if btn.role_id is not None:
        errors.add("val_template_button_has_role", location=location)
    if btn.label is None and btn.emoji is None:
        errors.add("val_template_button_needs_label", location=location)
    if btn.template_ref and not _TEMPLATE_ID_RE.match(btn.template_ref):
        errors.add("val_template_button_invalid_id", location=location, template=btn.template_ref)


def _validate_button_identity(
    location: str, btn: ButtonNode, seen: _SeenButtons, errors: _Errors
) -> None:
    if btn.template_ref is not None:
        _validate_template_button(location, btn, errors)
        if btn.template_ref in seen.template_refs:
            errors.add(
                "val_template_button_duplicate", location=location, template=btn.template_ref
            )
        else:
            seen.template_refs.add(btn.template_ref)
        return

    if btn.role_id is not None:
        if btn.role_id in seen.role_ids:
            errors.add("val_role_id_duplicate", location=location, role_id=btn.role_id)
        else:
            seen.role_ids.add(btn.role_id)
        if not (_MIN_SNOWFLAKE <= btn.role_id <= _MAX_SNOWFLAKE):
            errors.add("val_role_id_invalid", location=location, role_id=btn.role_id)
        return

    if btn.label is None:
        errors.add("val_button_needs_label_for_name", location=location)
        return

    label_key = btn.label.lower()
    if label_key in seen.role_names:
        errors.add("val_role_name_duplicate", location=location, name=btn.label)
    else:
        seen.role_names.add(label_key)


def _validate_url_button(location: str, btn: ButtonNode, errors: _Errors) -> None:
    assert btn.url is not None
    if not btn.url.startswith(("http://", "https://")):
        errors.add("val_url_button_invalid_url", location=location, url=btn.url)
    if btn.role_id is not None:
        errors.add("val_url_button_has_role", location=location)
    if btn.template_ref is not None:
        errors.add("val_url_button_has_template", location=location)
    if btn.color not in {"grey", "blurple"}:
        errors.add("val_url_button_color", location=location, color=btn.color)


def _validate_button_row(
    row_idx: int, row: ActionRowGroup, seen: _SeenButtons, errors: _Errors
) -> None:
    if len(row.buttons) > 5:
        errors.add("val_row_too_many_buttons", row=row_idx, count=len(row.buttons))

    location = translator.translate("val_location_row", lang=errors.lang, row=row_idx)
    _validate_buttons(location, row.buttons, seen, errors)


def _validate_buttons(
    location: str, buttons: list[ButtonNode], seen: _SeenButtons, errors: _Errors
) -> None:
    for btn in buttons:
        if btn.url is not None:
            _validate_url_button(location, btn, errors)
            continue

        if btn.disabled:
            if btn.label is None and btn.emoji is None:
                errors.add("val_disabled_button_needs_label", location=location)
            if btn.template_ref is not None:
                _validate_template_button(location, btn, errors)
            if (
                btn.template_ref is None
                and btn.role_id is not None
                and not (_MIN_SNOWFLAKE <= btn.role_id <= _MAX_SNOWFLAKE)
            ):
                errors.add("val_role_id_invalid", location=location, role_id=btn.role_id)
            continue

        _validate_button_identity(location, btn, seen, errors)

        if btn.template_ref is not None:
            continue

        if btn.label is None and btn.emoji is None:
            errors.add("val_button_needs_label", location=location, role_id=btn.role_id)

        if btn.color not in _VALID_COLORS:
            errors.add(
                "val_button_invalid_color", location=location, role_id=btn.role_id, color=btn.color
            )

        if btn.mode not in _VALID_MODES:
            errors.add(
                "val_button_invalid_mode", location=location, role_id=btn.role_id, mode=btn.mode
            )


def _validate_section(idx: int, node: SectionNode, errors: _Errors) -> None:
    if not (1 <= len(node.children) <= 3):
        errors.add("val_section_children", index=idx, count=len(node.children))

    if isinstance(node.accessory, ThumbnailNode):
        if not node.accessory.url.startswith(("http://", "https://")):
            errors.add("val_thumbnail_invalid_url", index=idx, url=node.accessory.url)
        if node.accessory.description is not None and len(node.accessory.description) > 256:
            errors.add(
                "val_thumbnail_description_length",
                index=idx,
                length=len(node.accessory.description),
            )
    else:
        location = translator.translate("val_location_section", lang=errors.lang, index=idx)
        _validate_buttons(location, [node.accessory], _SeenButtons(), errors)


def _validate_image(idx: int, node: ImageNode, errors: _Errors) -> None:
    if not node.url.startswith(("http://", "https://")):
        errors.add("val_image_invalid_url", index=idx, url=node.url)


def _validate_gallery(idx: int, node: GalleryNode, errors: _Errors) -> None:
    if len(node.items) < 1:
        errors.add("val_gallery_empty", index=idx)
    if len(node.items) > 10:
        errors.add("val_gallery_too_many", index=idx, count=len(node.items))
    for item_idx, item in enumerate(node.items, start=1):
        if not item.url.startswith(("http://", "https://")):
            errors.add("val_gallery_item_invalid_url", index=idx, item=item_idx, url=item.url)


def validate(template: ParsedTemplate, *, lang: str) -> list[str]:
    errors = _Errors(lang)

    _validate_webhook(template, errors)

    action_rows = [node for node in template.nodes if isinstance(node, ActionRowGroup)]

    if len(action_rows) > 5:
        errors.add("val_too_many_rows", count=len(action_rows))

    seen = _SeenButtons()
    for row_idx, row in enumerate(action_rows, start=1):
        _validate_button_row(row_idx, row, seen, errors)

    for sep_idx, sep in enumerate(
        (node for node in template.nodes if isinstance(node, SeparatorNode)), start=1
    ):
        if sep.size not in _VALID_SIZES:
            errors.add("val_separator_invalid_size", index=sep_idx, size=sep.size)

    for img_idx, img in enumerate(
        (node for node in template.nodes if isinstance(node, ImageNode)), start=1
    ):
        _validate_image(img_idx, img, errors)

    for gal_idx, gal in enumerate(
        (node for node in template.nodes if isinstance(node, GalleryNode)), start=1
    ):
        _validate_gallery(gal_idx, gal, errors)

    for sec_idx, sec in enumerate(
        (node for node in template.nodes if isinstance(node, SectionNode)), start=1
    ):
        _validate_section(sec_idx, sec, errors)

    return errors.messages
