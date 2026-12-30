"""Outpace Windows release signing using a dedicated AWS KMS key."""

import base64
import json
import re
import subprocess

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_der_public_key

REGION = "us-west-2"
ALIAS = "alias/outpace/windows-update"
ALGORITHM = "ED25519_SHA_512"


def request(profile, operation, key, *args):
    result = subprocess.run(
        [
            "aws",
            "--profile",
            profile,
            "--region",
            REGION,
            "--no-cli-pager",
            "--output",
            "json",
            "--cli-binary-format",
            "base64",
            "kms",
            operation,
            "--key-id",
            key,
            *args,
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )
    return json.loads(result.stdout)


def resolve(profile):
    result = request(profile, "get-public-key", ALIAS)
    arn = result["KeyId"]
    if (
        not re.fullmatch(rf"arn:aws:kms:{REGION}:\d{{12}}:key/[0-9a-f-]{{36}}", arn)
        or result["KeyUsage"] != "SIGN_VERIFY"
        or result["KeySpec"] != "ECC_NIST_EDWARDS25519"
        or ALGORITHM not in result["SigningAlgorithms"]
    ):
        raise ValueError("Expected an Ed25519 KMS signing key in " + REGION)
    public = load_der_public_key(base64.b64decode(result["PublicKey"], validate=True))
    if not isinstance(public, Ed25519PublicKey):
        raise TypeError("Invalid KMS public key type")
    return arn, public


def sign(profile, pin, payload):
    if not 0 < len(payload) <= 4096:
        raise ValueError("Invalid KMS message length")
    arn, public = resolve(profile)
    if public.public_bytes_raw() != pin:
        raise ValueError("KMS key differs from the installed update key")
    # Resolve once, then use the immutable key ARN even if the alias moves.
    result = request(
        profile,
        "sign",
        arn,
        "--message-type",
        "RAW",
        "--signing-algorithm",
        ALGORITHM,
        "--message",
        base64.b64encode(payload).decode("ascii"),
    )
    if result["KeyId"] != arn or result["SigningAlgorithm"] != ALGORITHM:
        raise ValueError("Unexpected KMS signer or algorithm")
    signature = base64.b64decode(result["Signature"], validate=True)
    try:
        public.verify(signature, payload)
    except InvalidSignature as exc:
        raise ValueError("KMS returned an invalid signature") from exc
    return signature
