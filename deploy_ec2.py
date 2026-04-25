import boto3
import time
import zipfile
import os

ec2 = boto3.client('ec2', region_name='us-east-2')
s3 = boto3.client('s3', region_name='us-east-2')

print("1. Zipping backend...")
with zipfile.ZipFile('backend.zip', 'w') as z:
    for root, dirs, files in os.walk('.'):
        if '.git' in root or '__pycache__' in root or 'node_modules' in root or 'venv' in root: continue
        for file in files:
            z.write(os.path.join(root, file), os.path.relpath(os.path.join(root, file), '.'))

bucket = 'long-text-benchmark-frontend-487219502257'
print("2. Uploading to public S3 bucket for EC2 bootstrap...")
s3.upload_file('backend.zip', bucket, 'backend.zip')

print("3. Setting up Security Group...")
try:
    sg_res = ec2.create_security_group(GroupName='long-text-benchmark-sg', Description='Allow 8008')
    sg_id = sg_res['GroupId']
    ec2.authorize_security_group_ingress(
        GroupId=sg_id,
        IpPermissions=[
            {'IpProtocol': 'tcp', 'FromPort': 8008, 'ToPort': 8008, 'IpRanges': [{'CidrIp': '0.0.0.0/0'}]},
            {'IpProtocol': 'tcp', 'FromPort': 22, 'ToPort': 22, 'IpRanges': [{'CidrIp': '0.0.0.0/0'}]}
        ]
    )
except Exception:
    sg_id = ec2.describe_security_groups(GroupNames=['long-text-benchmark-sg'])['SecurityGroups'][0]['GroupId']

print("4. Launching EC2 Instance...")
userdata = f"""#!/bin/bash
yum update -y
yum install -y python3 python3-pip wget unzip
pip3 install boto3 requests python-dotenv
cd /home/ec2-user
wget http://{bucket}.s3-website.us-east-2.amazonaws.com/backend.zip
unzip backend.zip -d app_backend
cd app_backend
# Run the python server and keep it alive
nohup python3 run_server.py > server.log 2>&1 &
"""

ami_id = 'ami-09040d770ffe2224f' # Amazon Linux 2023 us-east-2
instances = ec2.run_instances(
    ImageId=ami_id,
    InstanceType='t2.micro',
    MinCount=1,
    MaxCount=1,
    SecurityGroupIds=[sg_id],
    UserData=userdata,
    TagSpecifications=[{'ResourceType': 'instance', 'Tags': [{'Key': 'Name', 'Value': 'Benchmark Backend Server'}]}]
)

instance_id = instances['Instances'][0]['InstanceId']
print("Instance ID:", instance_id)
print("Waiting for Public IP...")
while True:
    res = ec2.describe_instances(InstanceIds=[instance_id])
    state = res['Reservations'][0]['Instances'][0]['State']['Name']
    if state == 'running':
        public_ip = res['Reservations'][0]['Instances'][0].get('PublicIpAddress')
        if public_ip:
            print(f"\n========================================")
            print(f"EC2 PUBLIC IP: {public_ip}")
            print(f"BACKEND URL: http://{public_ip}:8008/api/run")
            print(f"========================================\n")
            with open("ec2_ip.txt", "w") as f: f.write(public_ip)
            break
    time.sleep(2)
