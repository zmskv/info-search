FROM gcc:14-bookworm AS builder
WORKDIR /src
COPY lab7-8/Makefile lab7-8/engine.c lab7-8/index.c lab7-8/index.h lab7-8/search.c ./
RUN make build/engine

FROM python:3.12-slim-bookworm
WORKDIR /app/lab7-8
COPY --from=builder /src/build/engine ./build/engine
COPY lab3/main.py /app/lab3/main.py
COPY lab4/stemmer.py /app/lab4/stemmer.py
COPY lab7-8/main.py .
CMD ["python", "main.py", "serve", "--host", "0.0.0.0", "--index", "/indexes/stem.idx", "--prefer-exact", "/indexes/exact.idx"]
