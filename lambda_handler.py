import json
import base64
import os
import uuid
import boto3
from app.workflow import handle_run_request

def lambda_handler(event, context):
    """
    AWS Lambda entry point for API Gateway proxy integration.
    Allows deploying the backend directly without running a server.
    """
    try:
        # ASYNC TASK ENTRY POINT:
        if event.get('async_task'):
            run_id = event['run_id']
            try:
                body_dict = json.loads(event['body'])
                body_dict['runId'] = run_id # Ensure workflow uses the match ID
                payload, status = handle_run_request(json.dumps(body_dict).encode('utf-8'))
                print(f"Finished processing run {run_id}, status: {status.value}")
                
                # Save results to S3 for frontend to poll
                s3 = boto3.client('s3')
                s3.put_object(
                    Bucket='long-text-benchmark-frontend-487219502257',
                    Key=f'runs/{run_id}.json',
                    Body=json.dumps(payload, ensure_ascii=False),
                    ContentType='application/json'
                )
            except Exception as e:
                # Save the error to S3 so user knows it crashed
                s3 = boto3.client('s3')
                s3.put_object(
                    Bucket='long-text-benchmark-frontend-487219502257',
                    Key=f'runs/{run_id}.json',
                    Body=json.dumps({"error": f"Async Fatal Error: {str(e)}", "runId": run_id}),
                    ContentType='application/json'
                )
            return {"statusCode": 200}
    
        # Handle CORS preflight explicitly internally so it doesn't try to JSON parse it
        if event.get('requestContext', {}).get('http', {}).get('method') == 'OPTIONS' or event.get('httpMethod') == 'OPTIONS':
            return {
                "statusCode": 204,
                "headers": {
                    "Access-Control-Allow-Origin": "*",
                    "Access-Control-Allow-Methods": "*",
                    "Access-Control-Allow-Headers": "*"
                },
                "body": ""
            }
            
        body = event.get('body', '')
        if event.get('isBase64Encoded', False):
            body = base64.b64decode(body).decode('utf-8')
        elif isinstance(body, bytes):
            body = body.decode('utf-8')
            
        # Launch Async Task and Return HTTP 202 to Client
        run_id = str(uuid.uuid4())
        lambda_client = boto3.client('lambda')
        lambda_client.invoke(
            FunctionName='LongTextBenchmarkWebHook',
            InvocationType='Event',
            Payload=json.dumps({"async_task": True, "run_id": run_id, "body": body})
        )
        
        async_response = {
            "runId": run_id,
            "status": "processing",
            "artifactUrl": f"http://long-text-benchmark-frontend-487219502257.s3-website.us-east-2.amazonaws.com/runs/{run_id}.json"
        }

        return {
            "statusCode": 202,
            "headers": {
                "Content-Type": "application/json",
                "Access-Control-Allow-Origin": "*" # CORS for static deploy
            },
            "body": json.dumps(async_response)
        }
    except Exception as e:
        return {
            "statusCode": 500,
            "headers": {
                "Content-Type": "application/json",
                "Access-Control-Allow-Origin": "*"
            },
            "body": json.dumps({"error": str(e)})
        }
