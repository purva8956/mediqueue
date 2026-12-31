
import os
import qrcode

# Your deployed Render website URL
RENDER_URL = os.environ.get("RENDER_URL")

# Your QR registration secret
QR_SECRET = os.environ.get("QR_SECRET")

if not RENDER_URL or not QR_SECRET:
    raise ValueError("Please set RENDER_URL and QR_SECRET first.")

# Remove trailing slash if present
RENDER_URL = RENDER_URL.rstrip("/")

# Registration URL
link = f"{RENDER_URL}/registration/{QR_SECRET}"

# Generate QR code
img = qrcode.make(link)

# Save QR code
os.makedirs("static", exist_ok=True)
with open("static/hospital_qr.png", "wb") as qr_file:
    img.save(qr_file, format="PNG")

print("QR code generated successfully!")
print("Registration URL:", link)
