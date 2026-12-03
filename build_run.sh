docker build -t wiz-controller .
mkdir -p wiz-data
docker run -d --name wiz-controller --network host \
  --user "$(id -u):$(id -g)" \
  --mount "type=bind,source=$PWD/wiz-data,target=/data" \
  --mount type=bind,source=/etc/localtime,target=/etc/localtime,readonly \
  wiz-controller
