from app.services.image import alert_to_prompt


def test_sentry_like_alert():
    text = alert_to_prompt(
        {
            "project": "frontend-portal",
            "message": "TypeError: props.data is undefined",
            "culprit": "src/views/Home.vue",
            "level": "error",
            "tags": {"page": "首页"},
        }
    )
    assert "Sentry" in text
    assert "props.data" in text
    assert "Home.vue" in text


def test_prometheus_like_alert():
    text = alert_to_prompt(
        {
            "alerts": [
                {
                    "status": "firing",
                    "labels": {"alertname": "CDNHighLatency"},
                    "annotations": {"summary": "cdn.example.com latency > 500ms"},
                }
            ]
        }
    )
    assert "Prometheus" in text
    assert "CDNHighLatency" in text
