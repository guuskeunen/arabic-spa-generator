import os

import boto3


def get_aws_region() -> str:
    region = (
        os.getenv("AWS_REGION")
        or os.getenv("AWS_DEFAULT_REGION")
        or boto3.session.Session().region_name
    )
    if not region:
        raise RuntimeError(
            "AWS region is not configured. Set AWS_REGION or AWS_DEFAULT_REGION."
        )
    return region
