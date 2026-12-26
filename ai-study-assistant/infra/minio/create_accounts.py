"""Buckets, and one MinIO account per service that reaches only its own bucket (the ``minio-setup`` service).

Safe to run again; also resets the accounts to the secrets given.
"""
import json
import os
import tempfile

from minio import Minio
from minio.credentials import StaticProvider
from minio.minioadmin import MinioAdmin

ENDPOINT = os.environ.get("MINIO_ENDPOINT", "minio:9000")
ROOT = os.environ["MINIO_ROOT_USER"], os.environ["MINIO_ROOT_PASSWORD"]
STUDY, LEARNING = os.environ["STUDY_BUCKET"], os.environ["LEARNING_BUCKET"]
READ = ["s3:GetObject", "s3:ListBucket", "s3:GetBucketLocation"]
ACCOUNTS = (
    ("asa-study", os.environ["STUDY_MINIO_SECRET"], STUDY, ["s3:*"]),
    ("asa-learning", os.environ["LEARNING_MINIO_SECRET"], LEARNING, ["s3:*"]),
    ("asa-index", os.environ["INDEX_MINIO_SECRET"], STUDY, READ),
)


def main() -> None:
    client = Minio(ENDPOINT, *ROOT, secure=False)
    for bucket in (STUDY, LEARNING):
        if not client.bucket_exists(bucket):
            client.make_bucket(bucket)
    admin = MinioAdmin(ENDPOINT, StaticProvider(*ROOT), secure=False)
    for name, secret, bucket, actions in ACCOUNTS:
        policy = {"Version": "2012-10-17", "Statement": [{
            "Effect": "Allow", "Action": actions,
            "Resource": [f"arn:aws:s3:::{bucket}", f"arn:aws:s3:::{bucket}/*"]}]}
        with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8") as file:
            json.dump(policy, file)
            file.flush()
            admin.policy_add(name, file.name)
        admin.user_add(name, secret)
        admin.policy_set(name, user=name)
        print(f"ready: {name} -> {bucket}")


if __name__ == "__main__":
    main()
