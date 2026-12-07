
import json
from unittest import mock

import pytest


def test_feed_adapter_parses_json_with_field_map_and_blocks_linkedin():
    from integrations.job_source_adapters import (
        JSONFeedAdapter,
    )

    payload = {
        "results": [
            {
                "position": "Python Developer",
                "company": "Acme",
                "description": "Python and AWS",
            }
        ]
    }

    raw_content = json.dumps(payload).encode("utf-8")

    # Mock HTTP response.
    resp = mock.MagicMock()
    resp.status_code = 200
    resp.is_redirect = False
    resp.is_permanent_redirect = False
    resp.headers = {"Content-Type": "application/json"}
    resp.iter_content.return_value = [raw_content]
    resp.raise_for_status.return_value = None
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = False

    # Public DNS result for the authorized API test.
    public_dns_result = [
        (2, 1, 6, "", ("93.184.216.34", 443))
    ]

    with (
        mock.patch(
            "integrations.job_source_adapters.socket.getaddrinfo",
            return_value=public_dns_result,
        ),
        mock.patch(
            "integrations.job_source_adapters.requests.get",
            return_value=resp,
        ) as get_request,
    ):
        adapter = JSONFeedAdapter(
            "https://api.example.com/jobs",
            headers={"X-API-Key": "k"},
            field_map={"position": "title"},
        )

        report = adapter.fetch()

        # Verify successful import.
        assert report.ok_count == 1, report.errors
        assert report.jobs[0].title == "Python Developer"
        assert report.jobs[0].company == "Acme"
        assert report.jobs[0].required_skills == ["Python", "AWS"]

        # Verify request configuration.
        kwargs = get_request.call_args.kwargs

        assert kwargs["headers"]["X-API-Key"] == "k"
        assert kwargs["headers"]["Accept"] == "application/json"
        assert kwargs["allow_redirects"] is False
        assert kwargs["stream"] is True

        resp.iter_content.assert_called_once_with(chunk_size=65536)

    # LinkedIn must be blocked and reported as an import error.
    linkedin_report = JSONFeedAdapter(
        "https://linkedin.com/api"
    ).fetch()

    assert linkedin_report.ok_count == 0
    assert any(
        "LinkedIn" in error
        for error in linkedin_report.errors
    )
