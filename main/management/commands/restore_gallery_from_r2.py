import os

import boto3
from django.conf import settings
from django.core.management.base import BaseCommand

from main.models import GalleryImage


class Command(BaseCommand):
    help = "R2 bucket ki gallery/ files ke liye GalleryImage records dobara bana deta hai"

    def handle(self, *args, **options):
        s3 = boto3.client(
            "s3",
            endpoint_url=settings.AWS_S3_ENDPOINT_URL,
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
            region_name="auto",
        )

        created = skipped = 0
        paginator = s3.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=settings.AWS_STORAGE_BUCKET_NAME, Prefix="gallery/"):
            for obj in page.get("Contents", []):
                key = obj["Key"]
                if key.endswith("/"):
                    continue
                if GalleryImage.objects.filter(image=key).exists():
                    skipped += 1
                    continue

                name = os.path.splitext(os.path.basename(key))[0]
                title = name.replace("-", " ").replace("_", " ").strip()[:200] or "Gallery"
                GalleryImage.objects.create(title=title, image=key)
                created += 1

        self.stdout.write(self.style.SUCCESS(f"Records bane: {created}, pehle se the: {skipped}"))