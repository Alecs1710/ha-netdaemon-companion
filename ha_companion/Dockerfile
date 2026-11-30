# Build stage: compile the apps from the source in this folder.
FROM mcr.microsoft.com/dotnet/sdk:10.0 AS build
WORKDIR /build
COPY src/ ./src/
RUN dotnet publish src/HaCompanion/HaCompanion.csproj -c Release -o /app

# Runtime: the official NetDaemon V6 add-on image (s6-overlay, bashio, .NET runtime).
# Keep this tag equal to the NetDaemon.* package versions in src/HaCompanion/HaCompanion.csproj.
FROM ghcr.io/net-daemon/netdaemon_addon6:26.43.1

COPY --from=build /app /app
# Replace the official start script with ours (it runs our pre-built app instead of the generic host).
COPY --chmod=755 run.sh /etc/s6-overlay/s6-rc.d/netdaemon_addon/run

LABEL io.hass.type="addon" io.hass.version="0.1.0"
