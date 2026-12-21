# Review only. Requires Dockerfile frontend >= 1.19 for COPY --exclude.
FROM ghcr.io/quenchworks/images/grafana:13.4.0@sha256:305b73887e68c016e513ff49e5fef704836c9ed0ce5088b1f346096fcca642b8 AS publisher
FROM scratch
# Never merge a signed plugin into a directory with leftover unsigned files.
COPY --from=publisher --exclude=usr/share/grafana/data/plugins-bundled / /
COPY --chown=0:0 prometheus/ /usr/share/grafana/data/plugins-bundled/prometheus/
COPY --chown=0:0 prometheus/MANIFEST.txt /usr/share/grafana/data/plugins-bundled/prometheus/MANIFEST.txt
ENV PATH=/usr/bin:/bin GF_PATHS_DATA=/var/lib/grafana GF_PATHS_LOGS=/var/log/grafana \
    GF_PATHS_PLUGINS=/var/lib/grafana/plugins GF_PATHS_PROVISIONING=/etc/grafana/provisioning \
    GF_PATHS_CONFIG=/etc/grafana/grafana.ini
USER 1001:1001
WORKDIR /usr/share/grafana
ENTRYPOINT ["/usr/bin/docker-entrypoint.sh"]
CMD ["cfg:plugins.allow_loading_unsigned_plugins="]
