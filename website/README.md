# Praetor — Services Site

A static site for Praetor, a security-led, engineering-backed practice, adapted from the structure of 717dev.com/services with original copy and a distinct dark/gold visual identity.

## Structure

- `index.html` — single-page site: hero, about, services (9 offerings), process, FAQ, CTA, footer
- `styles.css` — dark theme with gold accent, responsive layout
- `script.js` — mobile nav toggle and FAQ accordion

## Run locally

No build step required — open `index.html` directly, or serve it:

```bash
cd website
python3 -m http.server 8000
```

Then visit `http://localhost:8000`.
