# data_generator.py - Message content and attachments for the load test
import os
import random

import config

_WORDS = (
    "agenda budget calendar draft forecast invoice meeting minutes notes office "
    "plan policy project quarter report review schedule summary team update"
).split()

_NAMES = ("Alex", "Sam", "Jordan", "Taylor", "Morgan", "Riley", "Casey", "Jamie")

_TEMPLATES = {
    "marketing": """
<html><body>
<h2>Special offer just for you</h2>
<p>Dear {name},</p>
<p>We have an exclusive offer that expires soon.</p>
</body></html>
""",
    "transactional": """
<html><body>
<h2>Order confirmation</h2>
<p>Dear {name},</p>
<p>Your order #{order_id} has been confirmed.</p>
<p>Total: ${amount:.2f}</p>
</body></html>
""",
    "newsletter": """
<html><body>
<h1>Weekly newsletter</h1>
<p>Hello {name},</p>
<ul><li>Feature update</li><li>New blog post</li><li>Community spotlight</li></ul>
</body></html>
""",
    "plain_text": """
Hi {name},

This is a simple text message for testing purposes.

Regards,
Test System
""",
}

# Attachment files, created once in test_data/attachments with random bytes.
_ATTACHMENT_SIZES = {
    "sample.pdf": 1024 * 1024,
    "image.jpg": 512 * 1024,
    "document.docx": 2 * 1024 * 1024,
    "spreadsheet.xlsx": 3 * 1024 * 1024,
    "presentation.pptx": 5 * 1024 * 1024,
    "large_file.zip": config.MAX_ATTACHMENT_SIZE_BYTES,
}


class TestDataGenerator:
    """Generate test message content and attachments."""

    def __init__(self):
        self.attachments = self._create_attachments()

    @staticmethod
    def _create_attachments():
        config.ATTACHMENTS_DIR.mkdir(parents=True, exist_ok=True)
        attachments = []
        for filename, size in _ATTACHMENT_SIZES.items():
            size = min(size, config.MAX_ATTACHMENT_SIZE_BYTES)
            path = config.ATTACHMENTS_DIR / filename
            if not path.exists() or path.stat().st_size != size:
                with open(path, "wb") as f:
                    f.write(os.urandom(size))
            attachments.append({"path": str(path), "bytes": size})
        return attachments

    def generate_email_content(self, email_type="random"):
        if email_type == "random":
            email_type = random.choice(list(_TEMPLATES))
        return {
            "subject": " ".join(random.choices(_WORDS, k=6)).capitalize(),
            "body": _TEMPLATES[email_type].format(
                name=random.choice(_NAMES),
                order_id=random.randint(10000, 99999),
                amount=random.uniform(10.99, 299.99),
            ),
            "type": email_type,
        }

    def get_random_attachment(self):
        return random.choice(self.attachments)
