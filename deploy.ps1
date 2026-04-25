$ErrorActionPreference = "Stop"

Write-Host "Packaging Lambda..."
If (Test-Path lambda_pkg) { Remove-Item -Recurse -Force lambda_pkg }
New-Item -ItemType Directory -Force -Path lambda_pkg | Out-Null

# Lambda already has boto3. We only need requests and python-dotenv
pip install requests python-dotenv -t .\lambda_pkg | Out-Null

Copy-Item -Recurse -Path .\app -Destination .\lambda_pkg\app
Copy-Item -Recurse -Path .\prompts -Destination .\lambda_pkg\prompts
Copy-Item -Path .\lambda_handler.py -Destination .\lambda_pkg\

Write-Host "Creating zip..."
If (Test-Path deploy.zip) { Remove-Item -Force deploy.zip }
Compress-Archive -Path .\lambda_pkg\* -DestinationPath deploy.zip

Write-Host "Checking IAM Role..."
$roleName = "lambda-ex-long-benchmark"
$roleArn = ""
try {
    $role = aws iam get-role --role-name $roleName | ConvertFrom-Json
    $roleArn = $role.Role.Arn
    Write-Host "Role exists."
} catch {
    Write-Host "Creating IAM Role..."
    $policy = '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
    $role = aws iam create-role --role-name $roleName --assume-role-policy-document $policy | ConvertFrom-Json
    $roleArn = $role.Role.Arn
    aws iam attach-role-policy --role-name $roleName --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
    Write-Host "Waiting 15s for IAM propagation..."
    Start-Sleep -Seconds 15
}

Write-Host "Checking Lambda Function..."
$funcName = "LongTextBenchmarkGenerator"
try {
    aws lambda get-function --function-name $funcName 2>$null | Out-Null
    Write-Host "Updating Lambda code..."
    aws lambda update-function-code --function-name $funcName --zip-file fileb://deploy.zip | Out-Null
    Start-Sleep -Seconds 5
} catch {
    Write-Host "Creating Lambda function..."
    aws lambda create-function --function-name $funcName --runtime python3.11 --role $roleArn --handler lambda_handler.lambda_handler --zip-file fileb://deploy.zip --timeout 300 | Out-Null
}

try {
    Write-Host "Configuring Function URL..."
    $urlConfig = aws lambda create-function-url-config --function-name $funcName --auth-type NONE --cors '{"AllowOrigins":["*"], "AllowHeaders":["*"], "AllowMethods":["*"]}' | ConvertFrom-Json
    Write-Host "FUNCTION_URL: $($urlConfig.FunctionUrl)"
} catch {
    try {
        $urlConfig = aws lambda get-function-url-config --function-name $funcName | ConvertFrom-Json
        Write-Host "FUNCTION_URL: $($urlConfig.FunctionUrl)"
    } catch {
        Write-Host "Could not retrieve Function URL. Exception: $_"
    }
}
