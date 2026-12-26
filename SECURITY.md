# Security

## Supported use

PDF-GPT is meant for one person on their own computer. Both servers listen on `127.0.0.1` by default. It is not designed to be exposed to a network or to serve several users.

Only the latest version on `main` receives fixes.

## What is in place

- Uploads are checked for extension, PDF signature and size, and stored under generated names. The original name is only displayed.
- Requests with an unexpected `Host` header are rejected, and CORS is off, so other websites cannot read data from the API.
- Metadata is stored as JSON. No pickle files are loaded.
- Internal errors are logged, not returned to clients. Questions, answers and document text are not logged.
- Markdown images in answers are not rendered, because a manipulated PDF could use them to send document text to a remote server.

## Known limitations

- **No authentication.** Every program and user on the machine can use the API, read indexed text and delete documents. If you change `FLASK_HOST` or Streamlit's `address`, so can everyone who reaches the port.
- **No encryption.** PDFs and extracted text are stored in plain form in `data/`. Connections use HTTP.
- **No rate limiting**, and uploads are processed within the request. The bundled servers are not hardened for production.
- **PDF parsing.** PDFs are parsed by PyMuPDF and pdfplumber without a sandbox. Be careful with files from untrusted sources and keep dependencies updated.
- **Prompt injection.** A document can contain text that steers the model. The prompt tells it to ignore such text, which is not a reliable defence. The model has no tools, so the effect is limited to misleading answers, including links you should not follow blindly.
- **Cross-site uploads.** A website you visit could send a file to `/upload` without being able to read the response.
- **Remote Ollama.** If `OLLAMA_HOST` points to another machine, document excerpts and questions are sent there. Use HTTPS.

## Reporting a vulnerability

Please do not open a public issue. Use **Report a vulnerability** on the repository's [Security tab](https://github.com/ayushkumar9122006/PDF-GPT/security). If that is not available, open an issue that asks for a private contact, without details.

Include the affected version or commit, the steps to reproduce and the impact you expect. Please allow time for a fix before publishing details. This is a volunteer project without guaranteed response times.
