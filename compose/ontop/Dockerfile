# Ontop with the JDBC drivers it needs (the image ships without database drivers):
# Trino's for the local lab, Databricks' for phase 7 (Ontop maps com.databricks.client.jdbc.Driver
# to its Spark SQL dialect).
ARG ONTOP_TAG
FROM ontop/ontop:${ONTOP_TAG}

ARG TRINO_JDBC_VERSION
ARG DATABRICKS_JDBC_VERSION
# ADD creates the jdbc folder with mode 700 for root; the image runs as user ontop.
USER root
ADD https://repo1.maven.org/maven2/io/trino/trino-jdbc/${TRINO_JDBC_VERSION}/trino-jdbc-${TRINO_JDBC_VERSION}.jar /opt/ontop/jdbc/
ADD https://repo1.maven.org/maven2/com/databricks/databricks-jdbc/${DATABRICKS_JDBC_VERSION}/databricks-jdbc-${DATABRICKS_JDBC_VERSION}.jar /opt/ontop/jdbc/
RUN chmod 755 /opt/ontop/jdbc && chmod 644 /opt/ontop/jdbc/*.jar
USER ontop
