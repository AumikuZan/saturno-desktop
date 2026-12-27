
-- Dock de apps (AGS): blur y animación
hl.layer_rule({ match = { namespace = "appdock[0-9]*" }, blur = true })
hl.layer_rule({ match = { namespace = "appdock[0-9]*" }, ignore_alpha = 0.3 })
hl.layer_rule({ match = { namespace = "appdock[0-9]*" }, animation = "slide" })
