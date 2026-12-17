const path = require('path');
const repo = path.resolve(__dirname, '../..');
module.exports = {apps:[{
  name:'strategy-atlas-collector', cwd:repo,
  script:path.join(__dirname,'collect.py'),
  interpreter:process.env.ARTE_PYTHON || path.join(repo,'.venv/bin/python'), args:'--watch',
  autorestart:true, restart_delay:10000, kill_timeout:5000,
  time:true, env:{PYTHONUNBUFFERED:'1',SHOWROOM_SKIP_SDK:'1'},
  out_file:path.join(__dirname,'state/collector-out.log'),
  error_file:path.join(__dirname,'state/collector-error.log')
}]};
