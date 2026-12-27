const base = db.getSiblingDB("healthcare_db")
for (const [user, role] of [["reader","read"],["writer","readWrite"]]) {
  const options = {pwd: require("fs").readFileSync("/run/secrets/"+user,"utf8").trim(),
                   roles:[{role,db:"healthcare_db"}]}
  if (base.getUser(user)) base.updateUser(user,options)
  else base.createUser({user,...options})
}
