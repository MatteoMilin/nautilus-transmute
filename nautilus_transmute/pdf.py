"""Pictures as PDF pages.

The PDF is written here rather than by ImageMagick, whose PDF writer is switched off by the
security policy Debian and Ubuntu ship.
"""
A4_INCHES = (210 / 25.4, 297 / 25.4)  # 210 × 297 mm


def a4_density(width, height):
    """DPI at which a picture fills an A4 page, portrait or landscape. Without it a 4000 px
    photo would make a page 55 inches wide. Small pictures stay small instead of being
    blown up."""
    short, long = A4_INCHES
    return max(72, min(max(width / short, height / long), max(width / long, height / short)))


def jpeg_page(jpeg, width, height):
    """A one-page PDF showing `jpeg`, the bytes of an 8-bit RGB JPEG, sized to fit A4. The
    JPEG goes in as it is: PDF readers decode it themselves."""
    dpi = a4_density(width, height)
    w, h = width * 72 / dpi, height * 72 / dpi  # in points
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.2f %.2f] /Resources << /XObject << /Im0 4 0 R >> >> "
        b"/Contents 5 0 R >>" % (w, h),
        stream(b"/Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB "
               b"/BitsPerComponent 8 /Filter /DCTDecode" % (width, height), jpeg),
        stream(b"", b"q %.2f 0 0 %.2f 0 0 cm /Im0 Do Q" % (w, h)),  # draw the picture over the whole page
    ]
    pdf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref = len(pdf)  # where each object starts, so readers can jump to them
    pdf += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    pdf += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    pdf += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(pdf)


def stream(dictionary, data):
    return b"<< %s /Length %d >>\nstream\n%s\nendstream" % (dictionary, len(data), data)
