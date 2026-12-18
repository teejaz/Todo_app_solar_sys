#!/bin/bash
set -e

# Package root source files directly (no duplicated deployment/ tree)
rm -f lambda-deployment.zip
zip -r lambda-deployment.zip lambda_function.py parser.py requirements.txt templates/index.html

echo "Uploading to Lambda..."
aws lambda update-function-code \
  --function-name ai-goal-visualizer-cheap-AIGoalVisualizerFunction-1fbqiNiNIqH3 \
  --zip-file fileb://lambda-deployment.zip \
  --region us-east-1

echo "Waiting for update to finish..."
aws lambda wait function-updated \
  --function-name ai-goal-visualizer-cheap-AIGoalVisualizerFunction-1fbqiNiNIqH3 \
  --region us-east-1

rm -f lambda-deployment.zip
echo "Deployment complete."
