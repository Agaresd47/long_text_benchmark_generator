import boto3
import zipfile
import os
import time
import subprocess

iam = boto3.client('iam')
lambda_client = boto3.client('lambda')

role_name = "lambda-ex-long-benchmark"
try:
    role = iam.get_role(RoleName=role_name)
    role_arn = role['Role']['Arn']
    print("Role exists.")
except iam.exceptions.NoSuchEntityException:
    print("Creating role...")
    policy = '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
    role = iam.create_role(RoleName=role_name, AssumeRolePolicyDocument=policy)
    role_arn = role['Role']['Arn']
    iam.attach_role_policy(RoleName=role_name, PolicyArn='arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole')
    time.sleep(15)

def package_lambda():
    pkg_dir = f"lambda_pkg_{int(time.time())}"
    if not os.path.exists(pkg_dir):
        os.makedirs(pkg_dir)
    print(f"Installing dependencies into {pkg_dir}...")
    subprocess.run(["pip", "install", "--upgrade", "requests", "python-dotenv", "-t", pkg_dir])
    
    print("Zipping...")
    with zipfile.ZipFile("deploy.zip", "w", zipfile.ZIP_DEFLATED) as zf:
        for root, dirs, files in os.walk(pkg_dir):
            for file in files:
                file_path = os.path.join(root, file)
                arcname = os.path.relpath(file_path, pkg_dir).replace("\\", "/")
                zf.write(file_path, arcname)
        for d in ["app", "prompts"]:
            for root, dirs, files in os.walk(d):
                if "__pycache__" in root: continue
                for file in files:
                    file_path = os.path.join(root, file)
                    arcname = file_path.replace("\\", "/")
                    zf.write(file_path, arcname)
        zf.write("lambda_handler.py", "lambda_handler.py")

package_lambda()

func_name = "LongTextBenchmarkWebHook"
with open("deploy.zip", "rb") as f:
    zip_bytes = f.read()

try:
    lambda_client.get_function(FunctionName=func_name)
    print("Updating function...")
    lambda_client.update_function_code(FunctionName=func_name, ZipFile=zip_bytes)
    lambda_client.update_function_configuration(FunctionName=func_name, MemorySize=512, Timeout=300)
    time.sleep(5)
except lambda_client.exceptions.ResourceNotFoundException:
    print("Creating function...")
    time.sleep(3)
    lambda_client.create_function(
        FunctionName=func_name,
        Runtime='python3.11',
        Role=role_arn,
        Handler='lambda_handler.lambda_handler',
        Code={'ZipFile': zip_bytes},
        Timeout=300,
        MemorySize=512
    )

try:
    print("Configuring URL...")
    res = lambda_client.create_function_url_config(
        FunctionName=func_name,
        AuthType='NONE',
        Cors={'AllowOrigins': ['*'], 'AllowHeaders': ['*'], 'AllowMethods': ['*']}
    )
    print("========================================")
    print("FUNCTION_URL:", res['FunctionUrl'])
    print("========================================")
except lambda_client.exceptions.ResourceConflictException:
    res = lambda_client.get_function_url_config(FunctionName=func_name)
    print("========================================")
    print("FUNCTION_URL:", res['FunctionUrl'])
    print("========================================")

print("Ensure env vars TRUSTED_PASSWORD and Provider Keys are set in the lambda console!")
