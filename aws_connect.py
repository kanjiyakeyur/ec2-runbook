"""
aws_connect.py - Connect to AWS and look up an EC2 instance.

Where do the credentials come from?
-----------------------------------
NOT from this project. No keys are written in code, .env files or this folder.

    * On your laptop -> the "server-update" profile in ~/.aws/credentials
                        (made by: aws configure --profile server-update)
    * On EC2         -> that profile doesn't exist there, so boto3 uses the
                        IAM role attached to the instance (no keys at all)

So the same code works on your laptop and on a server, without changes.
To use another profile for one run: AWS_PROFILE=other-profile python main.py acme-beta
"""

import os

import boto3


def get_session() -> boto3.Session:
    """Return a ready-to-use boto3 session. Raises RuntimeError with a hint if not set up."""
    profile = os.getenv("AWS_PROFILE", "server-update")  # a profile NAME in ~/.aws, not a secret

    if profile in boto3.Session().available_profiles:
        session = boto3.Session(profile_name=profile)  # laptop: keys from ~/.aws
    else:
        session = boto3.Session()  # EC2: IAM role attached to the instance

    if session.get_credentials() is None:
        raise RuntimeError("No AWS credentials found. Run: aws configure --profile server-update")
    if not session.region_name:
        raise RuntimeError("No AWS region set. Run: aws configure set region <region> --profile server-update")

    return session


def get_instance(session: boto3.Session, instance_id: str) -> dict:
    """Return the EC2 instance details (state, type, IPs, tags, ...) as a dict."""
    response = session.client("ec2").describe_instances(InstanceIds=[instance_id])
    return response["Reservations"][0]["Instances"][0]
