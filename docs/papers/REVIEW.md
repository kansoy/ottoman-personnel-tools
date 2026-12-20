# Note verification

Reviewed 21 December 2026 for version 0.1.8.

Both final PDFs have three A4 pages and Fatih Kansoy in the author metadata. All six rendered pages were visually inspected after the final content update: headings, paragraphs, quotations, commands, references, page numbers and Turkish characters are legible, with no clipping or overlap. The supplied fonts are embedded.

Both standalone PDFs were rebuilt with pdfLaTeX for this revision. Their hashes and mechanical checks appear in verification.json.

The CLI names and arguments were compared with the implemented help and schema. The Manuk and Zenop semantic readings were produced by following the skill. The CLI validated and exported these readings, in English and Turkish, with exact quotation/reference checks and CSV/SQLite cell matches. The final paper excerpts were checked against the two selected real transcriptions, including their exact supplied archival references. These are mechanical and editorial checks, not an estimate of historical extraction accuracy.

The single scholarly reference was checked against the author’s university publication record and the same TDV encyclopedia entry:

- Gülden Sarıyıldız (2009), “Sicill-i Ahvâl Defterleri,” *TDV İslâm Ansiklopedisi* 37: 134-136: https://avesis.istanbul.edu.tr/yayin/0b6be7b2-7c25-45cc-943c-c16c7abde025/sicill-i-ahval-defterleri

The author block in both language editions links to kansoy@gmail.com and https://fatih.ai. The email is the author’s explicitly requested contact. The v0.1.5 revision ties the example’s subsequent religion and name to its exact conversion date, without assigning them to earlier periods, the whole conversion year or later periods by extrapolation. Source quotations, native dates and email remain unchanged. The validation note separately records the v0.1.3 numerical checks and Rumi month-label convention, and the v0.1.4 conversion review.

The v0.1.6 revision adds bounded recognition of Turkish dative day forms and complete four-digit years attached to named months to the helper and regressions. The paper body is unchanged apart from the release version. All 43 tests pass; source quotations and native dates remain unchanged.

The v0.1.7 revision adds bounded recognition of Turkish ablative day forms and lossless verification of CSV fields larger than the default parser limit. The paper body is unchanged apart from the release version. All 46 tests pass; source quotations and native dates remain unchanged.

The v0.1.8 revision adds cropped numeric quote rejection, month-calendar consistency checks, non-empty direct raw checks, HTR punctuation tolerance on Turkish compound days, reversed-segment and duplicate-biography rejection, typed SQLite analytical views, ordered Katip-Ahval JSONL page batch intake (`sicilahval katip`), and pure-Python EDA CSV/SVG outputs (`sicilahval eda`). The paper body is unchanged apart from the release version and date. All 55 tests pass; source quotations and native dates remain unchanged.

The notes include short excerpts from the two owner-approved real examples. The complete research corpus, original scans and research-specific tables are excluded.
