"""Pagination used by every list endpoint.

The React client reads `count` for AntD's Table `total`, which means the page
size limit has to be enforced server-side. Without `max_page_size`, `?page_size=100000`
turns a paginated endpoint into a full export.
"""

from __future__ import annotations

from rest_framework.pagination import PageNumberPagination


class WeatherPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100
