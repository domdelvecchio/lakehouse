ARG SPARK_TAG
FROM apache/spark:${SPARK_TAG}

ARG ICEBERG_VERSION
ARG ICEBERG_SPARK_RUNTIME
ARG MAVEN=https://repo1.maven.org/maven2/org/apache/iceberg

USER root
ADD --chmod=644 ${MAVEN}/${ICEBERG_SPARK_RUNTIME}/${ICEBERG_VERSION}/${ICEBERG_SPARK_RUNTIME}-${ICEBERG_VERSION}.jar /opt/spark/jars/
ADD --chmod=644 ${MAVEN}/iceberg-aws-bundle/${ICEBERG_VERSION}/iceberg-aws-bundle-${ICEBERG_VERSION}.jar /opt/spark/jars/
COPY --chmod=755 entrypoint.sh /opt/lab-entrypoint.sh
USER spark

ENV SPARK_CONF_DIR=/tmp/spark-conf
ENTRYPOINT ["/opt/lab-entrypoint.sh"]
CMD ["tail", "-f", "/dev/null"]
