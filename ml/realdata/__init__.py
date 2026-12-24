"""Bounded public research-data development pipeline; never imported by serving."""

__all__ = ['load_records', 'split_records', 'train_and_freeze', 'verify_freeze']


def __getattr__(name):
    if name not in __all__:
        raise AttributeError(name)
    from . import pipeline
    return getattr(pipeline, name)
