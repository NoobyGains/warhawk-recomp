"""Select a menu screenshot crop from measured picture and caption geometry."""

from dataclasses import dataclass


LEGACY_MENU_RECTS = {
    (1296, 759): (40, 48, 1256, 735),
    (1296, 688): (40, 48, 1256, 664),
    (1944, 1139): (40, 48, 1256, 735),
}


@dataclass(frozen=True)
class MenuViewport:
    frame_size: tuple[int, int]
    rect: tuple[int, int, int, int]
    source: str


def select_menu_viewport(
    frame_size: tuple[int, int],
    caption: tuple[int, int] | None,
    measured: tuple[int, int, int, int] | None,
    provisional: tuple[int, int, int, int] | None,
) -> MenuViewport | None:
    """Return a bounded crop or None when novel capture geometry is unverified.

    Sizes are (width, height) and rectangles use exclusive right and bottom
    edges. Caption geometry is the measured width and height of the top-left
    native window caption. The provisional crop is for legacy window captures.
    """
    width, height = frame_size
    if caption is None:
        return None
    caption_width, caption_height = caption
    if not (0 < caption_width <= width and 0 < caption_height < height):
        return None
    legacy = (caption_width == 1296 and provisional is not None
              and provisional == LEGACY_MENU_RECTS.get(frame_size))

    def in_window(rect):
        if rect is None:
            return False
        left, top, right, bottom = rect
        return 0 <= left < right <= caption_width and caption_height <= top < bottom <= height

    if in_window(measured):
        left, top, right, bottom = measured
        picture_width = right - left
        picture_height = bottom - top
        # Windowed port captures leave balanced side borders and room below the caption.
        if (90 * caption_width <= 100 * picture_width <= 98 * caption_width
                and 50 * abs(left - (caption_width - right)) <= caption_width
                and 12 * (top - caption_height) <= caption_width
                and 8 * picture_height <= 5 * picture_width
                and 8 * picture_width <= 17 * picture_height):
            if legacy and in_window(provisional) and all(
                    abs(a - b) <= 4 for a, b in zip(measured, provisional)):
                # Reproduce the historical RectLock snap for canonical captures.
                if abs(picture_width - 1216) <= 2:
                    right = left + 1216
                if abs(picture_height - 684) <= 2:
                    bottom = top + 684
                if in_window((left, top, right, bottom)):
                    measured = left, top, right, bottom
            return MenuViewport(frame_size, measured, 'measured')

    if legacy and in_window(provisional):
        return MenuViewport(frame_size, provisional, 'legacy')
    return None


def same_menu_viewport(previous: MenuViewport | None, current: MenuViewport | None) -> bool:
    """Check geometry agreement before carrying a semantic gate streak forward."""
    if (previous is None or current is None or current.frame_size != previous.frame_size
            or current.source != previous.source):
        return False
    width = min(current.rect[2] - current.rect[0], previous.rect[2] - previous.rect[0])
    tolerance = max(4, round(4 * width / 1216))
    return all(abs(a - b) <= tolerance for a, b in zip(previous.rect, current.rect))
