# Arabic SPA Generator

**Bilingual Sales & Purchase Agreements, generated from your CRM, with Arabic that is actually readable.**

For real estate agencies in the Gulf that close deals in Salesforce and still retype buyer,
seller and price details into Arabic contract templates by hand.

<p align="center">
  <img src="docs/assets/field-before.png" alt="Arabic sale price rendered by a naive PDF tool: letters disconnected and words in reverse order" width="49%">
  <img src="docs/assets/field-after.png" alt="The same sale price rendered by Arabic SPA Generator: connected script, right to left" width="49%">
  <br>
  <sub><b>Left:</b> what a typical PDF library makes of Arabic. <b>Right:</b> the same field from this service.</sub>
</p>

## The problem

A property sale in the UAE or Bahrain is signed on a Sales & Purchase Agreement (SPA) in English
and Arabic. The deal data already lives in the CRM: buyer, seller, unit, price, payment plan.
Yet the agreement is often still made by hand: someone copies every field into a Word or PDF
template, types the Arabic, checks the layout and exports it. Slow, and a typo in a price or a
passport number is a typo in a legal document.

Automating it looks easy until you print Arabic into a PDF. Arabic letters change shape
depending on their neighbours and the text runs right to left. Most PDF libraries handle neither,
so you get the left image above: letters split apart and words in the wrong order. On a contract,
that is unusable.

## What it does

One API call fills an agency's own agreement template with the deal data and returns a
download link to the finished PDF.

<p align="center">
  <img src="docs/assets/spa-after-p1.png" alt="Page 1 of a filled bilingual Sales & Purchase Agreement: parties, property and price, English on the left and Arabic on the right" width="49%">
  <img src="docs/assets/spa-after-p2.png" alt="Page 2: payment plan table, terms in English and Arabic, and signature blocks with names in both languages" width="49%">
</p>

- **Your template, untouched.** Upload the PDF your legal team already approved. Values are
  placed at exact positions on it; nothing about the layout is regenerated.
- **Correct Arabic.** Letters are joined into their proper forms, text runs right to left and
  is right-aligned by default, set in the Amiri typeface. English and Arabic sit side by side
  in the same document.
- **Fits the box.** Word wrap by real font metrics, vertical alignment, and truncation with
  warnings when a value is too long, so a long name never runs over a signature line.
- **Built for CRMs.** Async API with a callback: the CRM asks for an agreement and gets the
  download link back on the record when it is ready.
- **Multi-tenant.** Every customer org has its own templates, generated files and API keys,
  scoped per environment and per endpoint.

## Example PDFs

A two-page agreement (parties, property, price, payment plan, terms and signatures),
filled through the same code the API runs:

| File | What it is |
| --- | --- |
| [sample-spa-template.pdf](examples/pdfs/sample-spa-template.pdf) | The blank bilingual template, as an agency would upload it |
| [sample-spa-request.json](examples/pdfs/sample-spa-request.json) | The `POST /generate-spa` body that fills it: 44 text fields |
| [sample-spa-filled.pdf](examples/pdfs/sample-spa-filled.pdf) | The result |
| [sample-spa-unshaped.pdf](examples/pdfs/sample-spa-unshaped.pdf) | The same request with Arabic shaping switched off, for comparison |

<p align="center">
  <img src="docs/assets/spa-before-p1.png" alt="Page 1 of the same agreement without Arabic shaping: every Arabic value has disconnected letters in reverse order" width="49%">
  <br>
  <sub>Without shaping: the Arabic values are unreadable, while the template's own Arabic
  labels, made with proper tools, are fine.</sub>
</p>

All names, ID numbers, the property and the terms are fictional. Regenerate them with
`poetry run python scripts/demo_before_after.py`.

## Why not just ask ChatGPT or Claude?

For a draft, you can: a chat assistant writes Arabic well and will happily produce a contract.
An SPA is not a draft, though.

- **A contract must not be rewritten.** The wording of an SPA is approved by lawyers, and
  in Dubai the layout follows the official forms. A language model generates text; even when
  asked to only fill in blanks it can rephrase a clause, round a price or swap a date format.
  This service has no model in it at all: the wording and layout stay exactly what legal
  approved, and the values are exactly what is in the CRM.
- **The PDF is the hard part.** When a chat assistant makes a PDF, it writes code with a
  standard PDF library, and libraries like ReportLab do not shape Arabic out of the box. The
  result is often the broken text in the image at the top.
- **The data is already in Salesforce.** Pasting a buyer's name, passport number and price
  into a chat for every deal is slow, error-prone and sends client personal data to a
  third-party tool. Here the CRM calls the API directly; nothing is copied by hand.
- **It has to be repeatable and auditable.** The hundredth agreement comes out the same as
  the first, every generated file is stored per customer, download links expire, and access
  is controlled per key.

AI still has a place around it, for example to draft the clause library or translate a new
template once. The generation itself should be boring and exact.

## Connects with Salesforce (and any other CRM)

The API is designed around a Salesforce org:

- `customer_id` is the Salesforce org ID (15 or 18 characters, normalised to 18), so each org
  only sees its own templates and agreements.
- `options.opportunity_id` ties a generated agreement to the deal it belongs to.
- `options.callback_url` receives the result, so an Apex callout or a Flow can write the
  download link back to the Opportunity.
- Templates can be grouped per sales team with a `segment_tag`.

```
Salesforce Opportunity ──"Generate SPA"──▶ POST /generate-spa ─▶ queued (job_id)
                                                       │
                       callback with download link ◀───┘  PDF rendered and stored
```

The Salesforce package itself (button, Apex callout, callback handler) is not part of this
repository. Anything that can make an HTTPS request and receive a webhook can use the API the
same way: HubSpot, Zoho, Dynamics, n8n or a back-office script.

## How it is built

```mermaid
flowchart LR
    CRM[Salesforce / CRM] -->|POST /generate-spa<br>x-api-key| APIGW[API Gateway]
    APIGW --> SUB[Submitter Lambda<br>auth + validation]
    SUB -->|key policies| DDB[(DynamoDB)]
    SUB -->|job| SQS[[SQS queue]]
    SQS --> WRK[Worker Lambda<br>PyMuPDF render]
    WRK -->|template in, PDF out| S3[(S3)]
    WRK -->|callback: presigned link| CRM
```

- **Python, FastAPI, PyMuPDF**, with `arabic-reshaper` and `python-bidi` for shaping and
  direction ([app/utils/pdf_helpers.py](app/utils/pdf_helpers.py)).
- **AWS Lambda** container images behind API Gateway. Rendering runs async through SQS,
  because API Gateway cuts requests off at about 29 seconds.
- **Security**: per-key policies in DynamoDB bound to an environment, customer orgs and
  endpoints; callback URLs restricted to public HTTPS hosts; uploaded templates checked by
  file signature before they are accepted, and quarantined when they fail.
- **Release flow**: dev, staging and prod stages; an image is promoted to prod only after it
  ran in dev, with a disaster recovery runbook.

Details: [architecture](docs/ARCHITECTURE.md) · [API reference](docs/API_REFERENCE.md) ·
[API key operations](docs/OPERATIONS_API_KEYS.md) · [monitoring](docs/OPERATIONS_MONITORING.md) ·
[releases](docs/RELEASE_PROCEDURE.md) · [disaster recovery](docs/DISASTER_RECOVERY.md)

## Quick start

Requirements: Python 3.11 with [Poetry](https://python-poetry.org/).

```sh
poetry install --no-root

# Render the fictional before/after demo, no AWS needed
poetry run python scripts/demo_before_after.py   # writes tmp/arabic-demo/

# Run the API locally (needs a .env, see the API reference)
./scripts/run.sh                                 # http://127.0.0.1:8000/docs
```

A request places text items on a template:

```json
{
  "customer_id": "00D000000000000EAA",
  "template_id": "<id returned by POST /templates>",
  "texts": [
    {
      "content": "ليلى ناصر",
      "language": "ar",
      "position": { "page": 1, "x": 312, "y": 266, "width": 233, "height": 40 },
      "style": { "font_family": "Amiri", "font_size": 14 }
    }
  ],
  "options": { "callback_url": "https://example.my.salesforce.com/services/apexrest/spa" }
}
```

The full request format, template upload flow and configuration are in the
[API reference](docs/API_REFERENCE.md).

## License

MIT. See [LICENSE](LICENSE).
