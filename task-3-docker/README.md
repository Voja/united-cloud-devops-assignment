# Task 3 – Docker image

The `Dockerfile` and `.dockerignore` live in `task-2-geoip/` because the Docker build
context only sees its own directory, so the Dockerfile sits next to the code it packages.
The task is kept separate through the `task-3-docker-image` branch and its pull request.

- [Dockerfile](../task-2-geoip/Dockerfile)
- [.dockerignore](../task-2-geoip/.dockerignore)
- [Docker section in the Task 2 README](../task-2-geoip/README.md#docker-task-3)

```bash
cd task-2-geoip && docker build -t geoip-collector .
mkdir -p data && docker run -d --name geoip -v "$(pwd)/data:/data" --user "$(id -u):$(id -g)" geoip-collector
```

Image size: 79 MB on disk / 19.2 MB compressed.
