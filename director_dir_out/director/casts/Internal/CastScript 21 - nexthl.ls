on mouseDown
  global gChoice
  if gChoice = -1 then
    set the visible of sprite 61 to 1
  else
    set the visible of sprite 61 to 0
    set the member of sprite 43 to "AnswerConfirmhl"
    set the member of sprite 44 to "next"
    updateStage()
  end if
end
