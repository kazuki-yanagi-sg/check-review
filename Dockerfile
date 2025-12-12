FROM python:3.11-slim

WORKDIR /app

# Install git for git operations if needed inside container
RUN apt-get update && apt-get install -y git && rm -rf /var/lib/apt/lists/*

# Install python dependencies
# langchain-openai: for OpenAI GPT
# PyGithub: for GitHub API
RUN pip install --no-cache-dir langchain langchain-openai PyGithub

COPY . /app

CMD ["python", "rag_checker.py"]
