on enterFrame
  global gqbuffer, gLevel, gnum
  set the visible of sprite 61 to 0
  fetchQuestion()
  put "Test " into field "Status"
  put string(gLevel) after field "Status"
  put " Question " after field "Status"
  put string(gnum) after field "Status"
  put gqbuffer into field "onstage"
  setUnderline()
end
