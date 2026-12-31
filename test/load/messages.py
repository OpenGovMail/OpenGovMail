# messages.py - Build test messages of a given size mix
import textwrap
from email import policy
from email.message import EmailMessage

# (share, approximate size in bytes, has an attachment)
# The load test sends this mix: 70% about 4 KB, 25% about 40 KB, 5% with a 1 MB attachment.
LOAD_MIX = ((0.70, 4 * 1024, False), (0.25, 40 * 1024, False), (0.05, 1024 * 1024, True))

# Text that comes with an attachment.
ATTACHMENT_TEXT_SIZE = 2 * 1024

WORDS = (
    "account action agenda answer approve budget calendar change contract cost "
    "customer data deadline decision draft estimate feedback figure follow forecast "
    "invoice issue meeting minutes month notes office order plan policy priority "
    "project proposal quarter question release report request review risk schedule "
    "service status summary supplier support team thanks update week"
).split()


def pick(rng, mix):
    """Choose (size, has_attachment) from mix with rng."""
    value = rng.random()
    for share, size, attachment in mix:
        if value < share:
            return size, attachment
        value -= share
    return mix[-1][1], mix[-1][2]


def average_size(mix):
    """Approximate bytes per message for mix, counting base64 for attachments."""
    return sum(share * (ATTACHMENT_TEXT_SIZE + size * 4 / 3 if att else size) for share, size, att in mix)


def build(rng, *, sender, recipient, mix, date, message_id, headers=None, attachment_name="attachment.bin"):
    """
    A message as bytes with CRLF line endings, ready for SMTP.

    Everything random comes from rng, including the MIME boundary, so the same
    rng state gives the same bytes.
    """
    size, attachment = pick(rng, mix)
    text_size = ATTACHMENT_TEXT_SIZE if attachment else size
    words, length = [], 0
    while length < text_size:
        word = rng.choice(WORDS)
        words.append(word)
        length += len(word) + 1

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = recipient
    msg["Subject"] = " ".join(rng.choices(WORDS, k=6)).capitalize()
    msg["Date"] = date
    msg["Message-ID"] = message_id
    for name, value in (headers or {}).items():
        msg[name] = value
    msg.set_content(textwrap.fill(" ".join(words), 72) + "\n")
    if attachment:
        msg.add_attachment(rng.randbytes(size), maintype="application",
                           subtype="octet-stream", filename=attachment_name)
        # Python picks a random MIME boundary otherwise, which changes the bytes.
        msg.set_boundary(f"boundary-{rng.getrandbits(64):016x}")
    return msg.as_bytes(policy=policy.SMTP)
