import boto3
import json
import os
import mimetypes

s3 = boto3.client('s3')
sts = boto3.client('sts')
account_id = sts.get_caller_identity()["Account"]

bucket_name = f"long-text-benchmark-frontend-{account_id}"

try:
    s3.head_bucket(Bucket=bucket_name)
    print(f"Bucket {bucket_name} already exists.")
except:
    print(f"Creating bucket {bucket_name}...")
    try:
        region = s3.meta.region_name
        if region == 'us-east-1':
            s3.create_bucket(Bucket=bucket_name)
        else:
            s3.create_bucket(Bucket=bucket_name, CreateBucketConfiguration={'LocationConstraint': region})
    except Exception as e:
        print(f"Error creating bucket: {e}")

print("Disabling Block Public Access...")
s3.delete_public_access_block(Bucket=bucket_name)

policy = {
    "Version": "2012-10-17",
    "Statement": [
        {
            "Sid": "PublicReadGetObject",
            "Effect": "Allow",
            "Principal": "*",
            "Action": "s3:GetObject",
            "Resource": f"arn:aws:s3:::{bucket_name}/*"
        }
    ]
}
print("Setting bucket policy...")
try:
    s3.put_bucket_policy(Bucket=bucket_name, Policy=json.dumps(policy))
except Exception as e:
    print("Hold on, waiting 2s for public access block propagation...")
    import time
    time.sleep(2)
    s3.put_bucket_policy(Bucket=bucket_name, Policy=json.dumps(policy))

print("Enabling Static Website Hosting...")
s3.put_bucket_website(
    Bucket=bucket_name,
    WebsiteConfiguration={
        'ErrorDocument': {'Key': 'index.html'},
        'IndexDocument': {'Suffix': 'index.html'}
    }
)

print("Uploading frontend files...")
static_dir = os.path.join("app", "static")
for root, dirs, files in os.walk(static_dir):
    for file in files:
        file_path = os.path.join(root, file)
        
        rel_path = os.path.relpath(file_path, static_dir).replace("\\", "/")
        if file == "index.html":
            s3_key = "index.html"
        else:
            s3_key = f"static/{rel_path}"
            
        content_type, _ = mimetypes.guess_type(file_path)
        if not content_type:
            content_type = "application/octet-stream"
        
        print(f"Uploading {s3_key} ({content_type})...")
        s3.upload_file(
            file_path,
            bucket_name,
            s3_key,
            ExtraArgs={'ContentType': content_type}
        )

region = s3.meta.region_name
url = f"http://{bucket_name}.s3-website.{region}.amazonaws.com/"
if region == 'us-east-1':
    url = f"http://{bucket_name}.s3-website-us-east-1.amazonaws.com/"

print("========================================")
print("FRONTEND S3 WEBSITE URL:", url)
print("========================================")
