FROM mcr.microsoft.com/mssql/server:2019-latest

USER root

RUN apt-get update && \
    apt-get install -y --no-install-recommends python3 python3-pip gcc g++ python3-dev libssl-dev unrar && \
    pip3 install --no-cache-dir --upgrade pip setuptools && \
    pip3 install --no-cache-dir pymssql==2.2.11 boto3 && \
    apt-get remove -y gcc g++ python3-dev && apt-get autoremove -y && \
    apt-get clean && rm -rf /var/lib/apt/lists/*

COPY import_worker.py /opt/import_worker.py

ENV ACCEPT_EULA=Y
ENV MSSQL_SA_PASSWORD=Str0ng!Imp0rt#99
ENV MSSQL_MEMORY_LIMIT_MB=1024

ENTRYPOINT ["python3", "/opt/import_worker.py"]
