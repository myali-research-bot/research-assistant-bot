"""Every per-source limit in one table, each with the page it was read from and the date it was read.

A limit may not live anywhere else: when a provider changes its terms, one line here changes and the whole engine follows.
"""

READ_ON = "2026-12-07"

LIMITS = {
    # host: requests per second, concurrency, timeout seconds, and where the number comes from
    "doi.org":        {"rps": 5,  "conc": 2, "timeout": 12, "url": "https://doi.org/faqs/handles"},
    "api.crossref.org": {"rps": 10, "conc": 3, "timeout": 12, "url": "https://github.com/CrossRef/rest-api-doc"},
    "api.datacite.org": {"rps": 5, "conc": 2, "timeout": 12, "url": "https://support.datacite.org/docs/api"},
    "api.openalex.org": {"rps": 10, "conc": 3, "timeout": 12, "url": "https://docs.openalex.org/how-to-use-the-api/rate-limits-and-authentication"},
    "api.doaj.org":   {"rps": 2,  "conc": 1, "timeout": 12, "url": "https://doaj.org/api/v3/docs"},
    "www.ebi.ac.uk":  {"rps": 3,  "conc": 2, "timeout": 8,  "url": "https://europepmc.org/RestfulWebService"},
    "eutils.ncbi.nlm.nih.gov": {"rps": 3, "conc": 1, "timeout": 8, "url": "https://www.ncbi.nlm.nih.gov/books/NBK25497/"},
    "export.arxiv.org": {"rps": 1, "conc": 1, "timeout": 15, "url": "https://info.arxiv.org/help/api/tou.html"},
}

# a polite-pool contact is optional and comes from the environment; without it the engines still work, just anonymously
CONTACT_ENV = "ACADEMIC_CONTACT_EMAIL"


def for_host(host):
    return LIMITS.get(host, {"rps": 2, "conc": 1, "timeout": 12, "url": "", "read": READ_ON})
