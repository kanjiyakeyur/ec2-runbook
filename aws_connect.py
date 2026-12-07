"""
aws_connect.py - Connect to AWS and look up an EC2 instance.

Where do the credentials come from?
-----------------------------------
NOT from this project. No keys are written in code, .env files or this folder.

    * On your laptop -> a profile in ~/.aws/credentials (made by: aws configure --profile <name>)
    * On EC2         -> that profile doesn't exist there, so boto3 uses the
                        IAM role attached to the instance (no keys at all)

So the same code works on your laptop and on a server, without changes.

Which profile? (one profile = one AWS account)
    1. "aws_profile" in the server config        <- servers in different accounts: set it per config
    2. else AWS_PROFILE, for one run: AWS_PROFILE=other-profile python main.py acme-beta
    3. else "server-update"
"""

import os

import boto3

DEFAULT_PROFILE = "server-update"


def choose_profile(config_profile: str | None = None) -> str:
    """The ~/.aws profile NAME to use (not a secret): the config's, else AWS_PROFILE, else the default."""
    return config_profile or os.getenv("AWS_PROFILE") or DEFAULT_PROFILE


def get_session(config_profile: str | None = None) -> boto3.Session:
    """Return a ready-to-use boto3 session. Raises RuntimeError with a hint if not set up."""
    profile = choose_profile(config_profile)

    if profile in boto3.Session().available_profiles:
        session = boto3.Session(profile_name=profile)  # laptop: keys from ~/.aws
    else:
        session = boto3.Session()  # EC2: IAM role attached to the instance

    if session.get_credentials() is None:
        raise RuntimeError(f"No AWS credentials found for profile '{profile}'. "
                           f"Run: aws configure --profile {profile}   (saved profiles: aws configure list-profiles)")
    if not session.region_name:
        raise RuntimeError(f"No AWS region set. Run: aws configure set region <region> --profile {profile}")

    return session


def get_instance(session: boto3.Session, instance_id: str) -> dict:
    """Return the EC2 instance details (state, type, IPs, tags, ...) as a dict."""
    response = session.client("ec2").describe_instances(InstanceIds=[instance_id])
    return response["Reservations"][0]["Instances"][0]
