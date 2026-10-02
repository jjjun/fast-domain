from io import BytesIO

from PIL import Image


def image_bytes(
    image_format: str = "PNG",
    *,
    size: tuple[int, int] = (2, 3),
    color: str = "red",
) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", size, color=color).save(buffer, format=image_format)
    return buffer.getvalue()


def image_file(
    image_format: str = "PNG",
    *,
    size: tuple[int, int] = (32, 32),
    color: str = "red",
) -> BytesIO:
    return BytesIO(image_bytes(image_format, size=size, color=color))


def png_bytes(
    *,
    size: tuple[int, int] = (32, 32),
    color: str = "red",
) -> bytes:
    return image_bytes("PNG", size=size, color=color)
