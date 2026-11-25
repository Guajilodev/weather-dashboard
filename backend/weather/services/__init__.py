"""Service layer for the weather pipeline.

Endpoints stay thin: they validate input, call into these modules and serialise
the result. Everything about caching, fallback and fan-out lives here.
"""
