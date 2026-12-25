"""Start the PDF-GPT backend: python app_back.py"""

import sys

from pdf_gpt.api import configure_logging, create_app
from pdf_gpt.config import ConfigError, load_settings
from pdf_gpt.vector_store import VectorStoreError


def main() -> None:
    try:
        settings = load_settings()
        configure_logging(settings)
        print("Starting PDF-GPT. The first run downloads the embedding model.")
        app = create_app(settings)
    except (ConfigError, VectorStoreError) as error:
        sys.exit(f"Cannot start PDF-GPT: {error}")

    print(f"Backend: http://{settings.flask_host}:{settings.flask_port}")
    app.run(
        host=settings.flask_host,
        port=settings.flask_port,
        debug=settings.flask_debug,
        use_reloader=False,  # the reloader would load the embedding model twice
    )


if __name__ == "__main__":
    main()
