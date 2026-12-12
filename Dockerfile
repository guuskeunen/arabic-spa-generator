# Use a slim Python base image for Lambda
FROM public.ecr.aws/lambda/python:3.12

# Set working directory
WORKDIR /app

# Install Poetry
RUN pip install --no-cache-dir poetry

# Copy dependency files first (for caching)
COPY pyproject.toml poetry.lock ./

# Install runtime dependencies only (exclude dev group)
RUN poetry config virtualenvs.create false \
    && poetry install --no-root

# Copy the rest of the application code
COPY . .

# Lambda handler (Mangum wraps FastAPI)
CMD ["app.main.handler"]