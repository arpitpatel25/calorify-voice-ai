FROM public.ecr.aws/lambda/python:3.12

# Copy V2 backend code
COPY calorify/ ${LAMBDA_TASK_ROOT}/calorify/

# Install dependencies (inside Linux container = correct binaries)
RUN pip install --no-cache-dir -r ${LAMBDA_TASK_ROOT}/calorify/requirements.txt
