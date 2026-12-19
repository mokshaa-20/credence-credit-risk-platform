import logging

from credence.config import Settings


def configure_logging(settings: Settings) -> logging.Logger:
    logger = logging.getLogger("credence")
    logger.setLevel(settings.log_level)
    logger.propagate = False

    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s %(levelname)s %(name)s: %(message)s"
            )
        )
        logger.addHandler(handler)

    return logger
